"""
Çatı ML çıkarım servisi — ana backend'den (backend/app/main.py) AYRI bir süreç.

NEDEN AYRI: torch + segmentation-models-pytorch + rasterio/shapely/pyproj gibi
ağır bağımlılıklar ana backend'in requirements.txt'ine karışmasın (deploy boyutu/
soğuk-başlangıç maliyeti) — ana backend buraya sadece HTTP ile (httpx) istek atar,
tıpkı TKGM/PVGIS proxy'lerinde yaptığı gibi (bkz. backend/app/tkgm.py, pvgis.py).

Akış (GET /tahmin?lat=..&lon=..):
  1. Koordinat Türkiye bbox'ı içindeyse TKGM'den parsel sorgulanır.
  2. Parsel bulunduysa VE küçükse (<= TKGM_MAX_ALAN_M2 -- büyük parsel=okul/
     fabrika/kampüs, konut değil, bkz. PROJE_DURUMU.md 2026-09-14 notları):
     (VEYA TKGM yoksa/basarisizsa OSM bina disHatti, bkz. _osm_footprint)
     footprint kanalı olarak `best_model_fpdrop3.pt`'ye verilir (bu model
     NL'de footprint VARKEN IoU=0.87 veriyor).
  3. Aksi halde (TR değil / footprint hiç bulunamadi): sadece Esri RGB ile
     `best_model_180ep.pt` (footprint'siz, TR gerçek senaryosu) kullanılır.
  4. Her iki durumda da TTA (8 dihedral dönüşüm ortalaması) uygulanır -- NL val
     setinde ölçülmüş, ücretsiz +~1.5-2 puan IoU kazancı (bkz. eval_tta.py).
  5. Tahmin edilen maskeden alan (m2) hesaplanıp döndürülür. Finansal
     hesaba (kwp'ye çevirme) KARIŞMAZ -- o iş backend/app/hesap.py'nin.

Çalıştırma: uvicorn ml_service.main:app --port 8001
(proje kökünde, ml_service'in bir üst dizininde çalıştırılmalı -- model dosyaları
 ve icloud_utils/train_model gibi modüller proje köküne göre bulunuyor.)
"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "1")

# Proje kökü (bu dosyanın bir üstü) -- model dosyaları ve icloud_utils burada.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import base64
import io
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import requests
import torch

torch.set_num_threads(1)
import segmentation_models_pytorch as smp
from affine import Affine
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image
from pyproj import Transformer
from rasterio.features import geometry_mask, shapes as rio_shapes
from scipy import ndimage
from shapely.geometry import shape, Point, Polygon as ShapelyPolygon
from shapely.ops import transform as sh_transform

log = logging.getLogger("ml_service")

GSD_M = 0.5  # metre/piksel -- model BU cozunurlukte egitildi, SABIT (degistirilemez)
PX_TABAN = 128     # footprint yoksa/kucukse (varsayilan 64m pencere) kullanilan piksel boyutu
PX_MAX = 512       # ust sinir (256m pencere) -- daha buyugu hem yavas/agir hem makul bina olcegi disi
KENAR_PAYI_M = 8.0  # footprint sinirindan pencereye birakilan pay (komsu baglam + model kenar hatasi icin)
WIN_M = PX_TABAN * GSD_M  # 64.0 -- SADECE footprint'siz/varsayilan durumda kullanilir, bkz. _pencere_px_sec
M2_PER_PX = GSD_M ** 2  # 0.25 m^2/piksel -- pencere boyutundan BAGIMSIZ, cozunurluk sabit oldugu icin

TR_BBOX = {"lat_min": 35.5, "lat_max": 42.3, "lon_min": 25.5, "lon_max": 44.9}
TKGM_MAX_ALAN_M2 = 2000.0  # bundan buyuk parsel (okul/kampus/fabrika) konut disi sayilir

TKGM_PARSEL_URL = "https://cbsapi.tkgm.gov.tr/megsiswebapi.v3.1/api/parsel/{lat}/{lon}"
ESRI_EXPORT_URL = "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/export"
_HTTP_TIMEOUT = 12.0

# Esri'nin CANLI ucretsiz mozaigi TR'de bolgeye gore degisken kalitede (bkz.
# _fetch_esri notu). Esri'nin "Wayback" arsivi (gecmis cekim tarihleri, ayni
# ucretsiz katman, apikey GEREKMEZ) bazi TR bolgelerinde CANLI'dan daha net
# cekimler iceriyor -- 2026-09-14'te Ankara/Cankaya'da buyuk bir binada elle
# dogrulandi (128x128 PNG: canli 8449B bulanik vs Wayback-2022-06 11653B
# net, ayni cati hatlari gozle secilir hale geliyor). AMA tek bir tarih TUM
# TR icin evrensel EN IYI degil -- Kadikoy/Konya'da CANLI daha iyi cikti.
# Bu yuzden HER istekte canli + asagidaki adaylar YARISTIRILIYOR (bkz.
# _fetch_esri), PNG boyutu (detay vekili, DUSUK_KALITE_ESIK_BAYT ile ayni
# mantik) en buyuk olan kullaniliyor. Tarihler coklu TR sehri (Ankara,
# Kadikoy, Izmir, Konya) elle taranarak bulundu; kalici degil, sadece
# deneysel olarak iyi cikan iki nokta -- ileride daha genis bir tarama ile
# genisletilebilir/degistirilebilir.
WAYBACK_CONFIG_URL = "https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json"
WAYBACK_ADAY_TARIHLERI = ["Wayback 2022-06-08", "Wayback 2017-05-31"]
_wayback_urls: dict[str, str] = {}  # tarih etiketi -> itemURL sablonu ({level}/{row}/{col})
_RESAMPLE = getattr(Image, "Resampling", Image).LANCZOS

# OSM bina footprint yedegi -- NEDEN: TKGM parseli ARSA sinirini verir (bahce
# dahil olabilir) VE gunluk sorgu kotasi var (2026-09-14'te doldu, "Gunluk
# sorgu limitini astiniz" HTTP 403 -- bkz. PROJE_DURUMU.md). TKGM yoksa/
# basarisizsa/cok buyukse OpenStreetMap'in ucretsiz, apikey GEREKTIRMEYEN
# Overpass API'sinden binanin GERCEK dis hattini (building=* poligonu) cekip
# AYNI footprint-kanalli modele (best_model_fpdrop3.pt) veriyoruz -- TKGM'den
# BILE daha iyi bir ipucu olabilir cunku parsel degil, doogrudan bina disHatti.
# Hizalama elle dogrulandi (Ankara/Cankaya buyuk bina + Kadikoy'de OSM
# poligonu Esri goruntusundeki cati hatlarini pikselde birebir takip ediyordu).
# Overpass'in tek/ana sunucusu (overpass-api.de) zaman zaman yavas/504 verebiliyor
# (paylasimli, ucretsiz kamu kaynagi) -- bu yuzden 2 ayna sirayla denenir.
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
# Overpass paylasimli/yavas olabiliyor (2026-09-14'te bazen HER IKI ayna da
# ~7s'lik zaman asimina kadar surebildigi gozlemlendi -- kullanicinin "buyuk
# bina secimi uzun suruyor" sorusuna yanit olarak eklendi). Ayni binaya
# tekrar tiklamak (test/kullanim sirasinda sik olur) COK sik -- ham Overpass
# yanitini (WGS84 elements, to_local'DAN BAGIMSIZ) kisa sureli onbellege
# alip agi tekrar yormuyoruz. Yerel geometri islemi (footprint secimi,
# to_local'a cevirme) HER ZAMAN taze calisir, sadece yavas AG cagrisi
# atlaniyor -- ilk tiklama yine tam suruyor, TEKRAR tiklamalar aninda doner.
_osm_cache: dict = {}   # (round(lat,4), round(lon,4)) -> (elements, ts)
_OSM_CACHE_TTL = 1800.0   # 30dk -- OSM bina verisi bu surede pratikte degismez
_OSM_CACHE_MAX = 300
OSM_ARAMA_YARICAP_M = 80.0   # tiklanan noktadan bu yaricap icindeki building=* way'leri --
                              # NEDEN 25 DEGIL: "around" bir way'i sadece HERHANGI BIR
                              # noktasi yaricap icindeyse buluyor -- buyuk bir binada
                              # (fabrika/depo, 100m+ uzunlukta) merkeze yakin bir yere
                              # tiklaninca en yakin kose/duvar 25m'den cok uzakta kalabiliyordu
                              # (2026-09-14'te kullanicinin kendi testinde boyle bir binada
                              # secim/alan tamamen yanlis cikti). "Iceren" kontrolu (asagida)
                              # zaten dogru binayi ayirt ediyor, gerisi guvenlik payi.
# DIKKAT: TKGM_MAX_ALAN_M2 buraya UYGULANAMAZ -- o parselin (arsa) buyuklugunu
# sinirliyor (buyuk parsel = konut disi ihtimali), ama OSM 'building' poligonu
# zaten binanin KENDISI -- Ankara/Cankaya buyuk bina TEK BASINA 17.436 m2
# (elle olculdu), Kadikoy'deki bir okul kompleksi 3.660 m2 -- ikisi de GERCEK,
# TEK bina, dogru footprint. 2000 m2 gibi bir esik "tikla-herhangi-bir-binaya"
# vaadinin tam da hedefledigi buyuk/kurumsal binalari YANLISLIKLA disliyordu
# (2026-09-14'te bulundu -- Ankara/Kadikoy ikisi de bu yuzden model-rgb-only'e
# dusuyordu). Burada SADECE gercekten bozuk/asiri veriye (yanlislikla bir
# mahalle/blok'un tamami tek 'building' olarak digitize edilmis olabilir)
# karsi son-care bir ust sinir var, gercek buyuk binalari degil.
OSM_MAX_ALAN_M2 = 50000.0
_OSM_TIMEOUT = 7.0           # 2 ayna PARALEL yaristirilir (bkz. _osm_footprint) -- en kotu durumda
                              # (ikisi de yavas/dususe) kullaniciyi bu kadar bekletip RGB-only'e
                              # duser; 12s'de bile bazi yogun bolgelerde (Kadikoy'de gozlemlendi)
                              # ikisi de zaman asimina ugrayabiliyordu -- 7s, "hizli calisirsa
                              # gercek kazanc, calismazsa kullaniciyi cok bekletme" dengesi


def _local_transformers(lat: float, lon: float):
    """Tiklanan noktaya ozel, GERCEK metre birimli yerel projeksiyon (azimuthal
    equidistant). NEDEN: Web Mercator (EPSG:3857) 'metre'leri ekvatordan
    uzaklastikca 1/cos(enlem) kadar sisirir -- 64m'lik pencereyi sabit 3857
    birimiyle kesersek TR enlemlerinde (~1/cos(41deg)^2 = ALAN'da ~1.75x) yanlis
    (sisirilmis) alan hesabina yol acar. AEQD, bu tek nokta etrafinda HER yonde
    gercek mesafeyi korur -- 64x64m pencere gercekten 64x64m olur."""
    aeqd = f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m +no_defs"
    to_local = Transformer.from_crs(4326, aeqd, always_xy=True).transform
    to_wgs = Transformer.from_crs(aeqd, 4326, always_xy=True).transform
    return to_local, to_wgs

app = FastAPI(title="Çatı ML Çıkarım Servisi")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])

_device = torch.device("cuda") if torch.cuda.is_available() else torch.device("cpu")
_model_rgb = None   # RGB-only, footprintsiz (best_model_180ep.pt -- 2026-09-14 gece
                     # 110->180 epoch'a uzatildi, val_IoU 0.612->0.6153, kucuk ama
                     # bedelsiz kazanc, ayni mimari/veri, ek risk yok)
_model_fp = None    # RGB+footprint, dropout+genisletme dayanikliligiyla egitildi (best_model_fpdrop2.pt,
                     # bkz. test_footprint_inflate.py -- 8m sisirilmis footprint'te bile gercek catiya
                     # IoU=0.81 kaliyor, tahmin/gercek alan orani 1.09x -- TKGM parseli icin GUVENLI)


@app.on_event("startup")
def _load_models():
    global _model_rgb, _model_fp
    log.info("modeller yukleniyor (cihaz=%s)...", _device)
    m1 = smp.Unet(encoder_name="resnet18", encoder_weights=None, in_channels=3, classes=1).to(_device)
    m1.load_state_dict(torch.load(os.path.join(ROOT, "best_model_180ep.pt"), map_location=_device))
    m1.eval()
    _model_rgb = m1

    m2 = smp.Unet(encoder_name="resnet34", encoder_weights=None, in_channels=4, classes=1).to(_device)
    m2.load_state_dict(torch.load(os.path.join(ROOT, "best_model_fpdrop3.pt"), map_location=_device))
    m2.eval()
    _model_fp = m2
    log.info("modeller hazir.")

    global _wayback_urls
    try:
        r = requests.get(WAYBACK_CONFIG_URL, timeout=_HTTP_TIMEOUT)
        r.raise_for_status()
        cfg = r.json()
        for tarih in WAYBACK_ADAY_TARIHLERI:
            for rel in cfg.values():
                if tarih in rel.get("itemTitle", ""):
                    _wayback_urls[tarih] = rel["itemURL"]
                    break
        log.info("Wayback goruntu adaylari yuklendi: %s", list(_wayback_urls))
    except Exception as e:
        log.warning("Wayback goruntu arsivi yuklenemedi, sadece canli Esri kullanilacak: %s", e)


def _tta_predict(model, x):
    """8 dihedral donusum ortalamasi (bkz. eval_full.py:tta_predict, ayni mantik)."""
    preds = []
    for k in range(4):
        xr = torch.rot90(x, k, dims=(2, 3))
        for flip in (False, True):
            xf = torch.flip(xr, dims=(3,)) if flip else xr
            with torch.no_grad():
                out = torch.sigmoid(model(xf))
            outf = torch.flip(out, dims=(3,)) if flip else out
            outr = torch.rot90(outf, -k, dims=(2, 3))
            preds.append(outr)
    return torch.stack(preds, dim=0).mean(dim=0)


def _tta_predict_karolu(model, x: torch.Tensor) -> torch.Tensor:
    """x, (1,C,px,px) -- px, PX_TABAN'in (128) tam kati (bkz. _pencere_px_sec).
    PX_TABAN'dan BUYUK goruntuleri PX_TABAN x PX_TABAN karolara bolup HER
    karoyu ayri ayri (_tta_predict ile) modelden gecirir, sonuclari geri
    birlestirir.

    NEDEN GEREKLI (2026-09-14, buyuk-bina denemesinde bulundu): model buyuk
    binalari kapsasin diye pencere PX_TABAN'in ustune cikarilinca (bkz.
    _pencere_px_sec), ilk denemede goruntu TEK PARCA olarak (orn. 512x512)
    dogrudan modele verildi -- model neredeyse HICBIR SEY tahmin etmedi
    (512x512'lik bir denemede 262.144 pikselin sadece 9'u 'cati' cikti).
    Kok sebep: model SADECE 128x128'de egitildi, 4 kat buyuk bir goruntude
    resnet encoder'in gordugu ozellik dagitimi/nesne-boyutu orani egitimdekinden
    o kadar farkli ki cikti anlamsizlasiyor (bilinen bir fenomen -- egitim/
    cikarim cozunurluk uyumsuzlugu). DUZELTME: standart "karolu cikarim"
    (tiled inference) -- her karo TAM egitim boyutunda (128x128), model
    kendi gordugu dagitimda kalmaya devam ediyor, buyuk goruntu sadece
    BIRDEN FAZLA bagimsiz 128x128 cikarima bolunuyor. px==PX_TABAN oldugunda
    (kucuk/varsayilan bina) bu fonksiyon TEK bir karoyla calisir, yani
    _tta_predict ile birebir ayni sonucu verir -- davranis degismiyor."""
    px = x.shape[-1]
    n = px // PX_TABAN
    if n <= 1:
        return _tta_predict(model, x)
    prob = torch.zeros(1, 1, px, px, device=x.device, dtype=torch.float32)
    for ty in range(n):
        for tx in range(n):
            y0, y1 = ty * PX_TABAN, (ty + 1) * PX_TABAN
            x0, x1 = tx * PX_TABAN, (tx + 1) * PX_TABAN
            prob[:, :, y0:y1, x0:x1] = _tta_predict(model, x[:, :, y0:y1, x0:x1])
    return prob


def _png_b64(arr: np.ndarray) -> str:
    """(H,W) veya (H,W,3) uint8 diziyi 'data:image/png;base64,...' string'ine cevirir."""
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _merkez_bilesen(pred_bin: np.ndarray) -> np.ndarray:
    """Merkeze en yakin bagli bileseni tutar (bkz. tr_demo/postprocess_center.py) --
    NL'de olculebilir katki yok ama zararsiz, TR domain-gap senaryosunda guvenlik agi."""
    lbl, n = ndimage.label(pred_bin)
    if n <= 1:
        return pred_bin
    center = (pred_bin.shape[0] // 2, pred_bin.shape[1] // 2)  # pencere degisken boyutlu olabilir, bkz. _pencere_px_sec
    best_lbl, best_dist = None, 1e18
    for i in range(1, n + 1):
        ys, xs = np.where(lbl == i)
        dist = (ys.mean() - center[0]) ** 2 + (xs.mean() - center[1]) ** 2
        if dist < best_dist:
            best_dist, best_lbl = dist, i
    return lbl == best_lbl


def _maske_poligonu(pred_bin: np.ndarray, transform: Affine, to_wgs):
    """Footprint'siz (RGB-only) durumda haritada/3B onizlemede SOYUT bir daire
    yerine modelin GERCEKTEN bulduğu sekli gostermek icin -- pred_bin (0/1
    raster) piksel maskesini vektor poligona cevirip WGS84 (lon,lat) halkasi
    olarak dondurur.

    NEDEN gerekli (2026-09-15, kullanicinin bulgusu): footprint (TKGM/OSM)
    yoksa frontend eskiden `parsel_poligon=None` oldugu icin haritada alani
    temsil eden SOYUT bir daire ciziyordu (bkz. gunes_harita.html >
    mlTahminGoster). Kullanici bunu "model dairesel bir cati mi buluyor"
    diye yorumladi -- aslinda daire sadece bir GOSTERGECTI, modelin gercek
    tahmini HER ZAMAN pikselli/dairesel-olmayan bir maskeydi, sadece haritada
    GOSTERILMIYORDU. Artik footprint yoksa modelin kendi maskesinin dis
    hatti kullaniliyor -- hem harita isaretcisi hem 3B onizleme artik HER
    durumda modelin gercekten bulduğu sekli gosteriyor, hicbir zaman soyut
    bir daire/kare degil."""
    if not pred_bin.any():
        return None
    en_buyuk, en_buyuk_alan = None, 0.0
    for geom, deger in rio_shapes(pred_bin.astype(np.uint8), transform=transform):
        if deger != 1:
            continue
        poly = shape(geom)
        if poly.area > en_buyuk_alan:
            en_buyuk_alan, en_buyuk = poly.area, poly
    if en_buyuk is None:
        return None
    return [list(to_wgs(vx, vy)) for vx, vy in en_buyuk.exterior.coords]


DUSUK_KALITE_ESIK_BAYT = 24000  # 128x128 PNG icin deneysel esik -- bkz. asagidaki not


def _lonlat_to_worldpx(lon: float, lat: float, z: int):
    """Standart slippy-map (Web Mercator) global piksel koordinati, 256px karo."""
    siny = min(max(math.sin(math.radians(lat)), -0.9999), 0.9999)
    scale = 256 * (2 ** z)
    x = scale * (0.5 + lon / 360.0)
    y = scale * (0.5 - math.log((1 + siny) / (1 - siny)) / (4 * math.pi))
    return x, y


def _fetch_wayback_crop(minlon, minlat, maxlon, maxlat, item_url: str, px: int, z: int = 19) -> np.ndarray:
    """Esri Wayback arsivinden (belirli gecmis cekim tarihi) bbox'i kapsayan
    karolari indirip birlestirir, tam bbox'a kirpar ve px x px'e olcekler --
    canli 'export' endpoint'inin (tek istekte bbox+boyut alan) yaptigini,
    Wayback'in sadece sabit-karo WMTS servisi oldugu icin elle yapiyoruz."""
    px0, py1 = _lonlat_to_worldpx(minlon, minlat, z)   # sol-alt (kucuk lon, kucuk lat)
    px1, py0 = _lonlat_to_worldpx(maxlon, maxlat, z)   # sag-ust (buyuk lon, buyuk lat)
    tx0, ty0 = int(px0 // 256), int(py0 // 256)
    tx1, ty1 = int(px1 // 256), int(py1 // 256)
    coords = [(tx, ty) for ty in range(ty0, ty1 + 1) for tx in range(tx0, tx1 + 1)]

    def _karo_getir(txy):
        tx, ty = txy
        url = item_url.format(level=z, row=ty, col=tx)
        r = requests.get(url, timeout=_HTTP_TIMEOUT, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        return txy, Image.open(io.BytesIO(r.content)).convert("RGB")

    canvas = Image.new("RGB", ((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256))
    with ThreadPoolExecutor(max_workers=max(1, len(coords))) as ex:  # karolar birbirinden bagimsiz IO -- paralel cekilir
        for (tx, ty), tile in ex.map(_karo_getir, coords):
            canvas.paste(tile, ((tx - tx0) * 256, (ty - ty0) * 256))
    crop = canvas.crop((int(px0 - tx0 * 256), int(py0 - ty0 * 256),
                         int(px1 - tx0 * 256), int(py1 - ty0 * 256)))
    crop = crop.resize((px, px), _RESAMPLE)
    return np.asarray(crop)


def _png_boyutu(arr: np.ndarray) -> int:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.tell()


def _fetch_esri(minlon, minlat, maxlon, maxlat, px: int):
    """bbox WGS84 (lon/lat) -- yerel-metre kutusu, tikalanan noktaya ozel AEQD'nin
    tersiyle lon/lat'a cevrilip buraya verilir (Web Mercator kutusuyla ISTEMEDEN
    farkli bir alan kesmemek icin, bkz. _local_transformers).
    (rgb_array, dusuk_kalite: bool) dondurur.

    NEDEN birden fazla kaynak: Esri World Imagery'nin CANLI (guncel) ucretsiz
    mozaigi TR genelinde ES DUZEYDE degil -- bazi bolgelerde (2026-09-14'te
    Ankara/Cankaya'daki BUYUK BIR BINADA bile!) z20+ 'stub'
    (bos/gerilmis) tile donuyor, z19'un kendisi de bulanik/dusuk-detay
    olabiliyor. Ayni ucretsiz Esri katmaninin "Wayback" arsivi (gecmis cekim
    tarihleri, apikey GEREKMEZ) bazi TR bolgelerinde CANLI'dan daha net --
    coklu TR sehri (Ankara/Kadikoy/Izmir/Konya) elle taranarak dogrulandi,
    ama tek bir tarih TUM Turkiye icin evrensel en iyi degil (bkz.
    WAYBACK_ADAY_TARIHLERI notu). Bu yuzden CANLI + Wayback adaylari HER
    istekte yaristirilir, en DETAYLI (PNG'ye en buyuk sikisan) kazanir --
    tipki DUSUK_KALITE_ESIK_BAYT esiginde kullanilan mantik. Duzgun/kalici
    cozum: Turkiye'nin resmi HGM ATLAS goruntusune gecmek (bkz.
    backend/parametreler.json > basemap.hgm, apikey gerekiyor,
    api.harita.gov.tr'den kurum tarafindan alinmali)."""
    def _canli_getir():
        r = requests.get(ESRI_EXPORT_URL, params={
            "bbox": f"{minlon},{minlat},{maxlon},{maxlat}", "bboxSR": "4326",
            "size": f"{px},{px}", "format": "png", "f": "image",
        }, timeout=_HTTP_TIMEOUT)
        r.raise_for_status()
        return "canli", np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"))

    def _wayback_getir(tarih, item_url):
        return tarih, _fetch_wayback_crop(minlon, minlat, maxlon, maxlat, item_url, px)

    adaylar = []  # [(etiket, rgb_array), ...]
    with ThreadPoolExecutor(max_workers=1 + len(_wayback_urls)) as ex:  # kaynaklar birbirinden bagimsiz -- paralel yaristirilir
        futures = {ex.submit(_canli_getir): "canli"}
        for tarih, item_url in _wayback_urls.items():
            futures[ex.submit(_wayback_getir, tarih, item_url)] = tarih
        for fut in futures:
            try:
                adaylar.append(fut.result())
            except Exception as e:
                log.warning("Goruntu kaynagi basarisiz (%s): %s", futures[fut], e)

    if not adaylar:
        raise RuntimeError("hicbir uydu goruntusu kaynagina ulasilamadi")

    boyutlar = [(etiket, arr, _png_boyutu(arr)) for etiket, arr in adaylar]
    etiket, arr, boyut = max(boyutlar, key=lambda t: t[2])
    log.info("goruntu kaynagi secildi: %s (%d bayt) -- adaylar: %s",
              etiket, boyut, {e: b for e, _, b in boyutlar})
    dusuk_kalite = boyut < DUSUK_KALITE_ESIK_BAYT
    return arr, dusuk_kalite


def _tkgm_parsel(lat: float, lon: float, to_local):
    """Basariliysa (poly_local, alan_m2, ozet) dondurur (poly_local: to_local ile
    GERCEK metre birimine cevrilmis parsel poligonu); aksi halde None."""
    try:
        r = requests.get(TKGM_PARSEL_URL.format(lat=f"{lat:.7f}", lon=f"{lon:.7f}"),
                          headers={"Accept": "application/json"}, timeout=_HTTP_TIMEOUT)
        if r.status_code != 200:
            return None
        parsel = r.json()
        alan = float(str(parsel["properties"].get("alan", "0")).replace(",", ""))
        if alan <= 0:
            return None
        poly_local = sh_transform(to_local, shape(parsel["geometry"]))
        return poly_local, alan, parsel["properties"].get("ozet")
    except Exception as e:
        log.warning("TKGM sorgusu basarisiz (%s,%s): %s", lat, lon, e)
        return None


def _osm_elements_getir(lat: float, lon: float) -> list:
    """Overpass'tan HAM 'elements' listesini ceker (WGS84, to_local'DAN
    BAGIMSIZ) -- bu yuzden kisa sureli onbelleklenebilir (bkz. _osm_cache
    notu). Ayni binaya (ornegin test sirasinda) tekrar tiklamak agi tekrar
    yormaz. 2 ayna PARALEL denenir (sirayla denemek en kotu durumda
    gecikmeyi 2 katina cikarirdi); ilk basariyla yanit veren kazanir."""
    key = (round(lat, 4), round(lon, 4))  # ~11m hassasiyet -- ayni binaya farkli piksel-tiklamalarini eslestirir
    now = time.time()
    hit = _osm_cache.get(key)
    if hit is not None and (now - hit[1]) < _OSM_CACHE_TTL:
        return hit[0]

    q = ("[out:json][timeout:20];way(around:%g,%f,%f)[building];out geom;"
         % (OSM_ARAMA_YARICAP_M, lat, lon))

    def _tek_ayna(url):
        # NOT: Overpass bazi varsayilan User-Agent'lari (orn. "python-requests/*")
        # 406 ile reddediyor -- acik bir UA gerekli (bkz. Overpass API kullanim notu).
        r = requests.post(url, data={"data": q}, timeout=_OSM_TIMEOUT,
                           headers={"User-Agent": "cati-ges-karar-destek/1.0"})
        r.raise_for_status()
        return r.json().get("elements", [])

    elements = []
    with ThreadPoolExecutor(max_workers=len(OVERPASS_URLS)) as ex:
        futures = {ex.submit(_tek_ayna, url): url for url in OVERPASS_URLS}
        for fut in as_completed(futures):
            try:
                elements = fut.result()
                break
            except Exception as e:
                log.warning("Overpass sorgusu basarisiz (%s): %s", futures[fut], e)

    if elements:  # sadece BASARILI sonuclar onbelleklenir -- gecici bir Overpass
        _osm_cache[key] = (elements, now)  # kesintisi bir sonraki tiklamada tekrar denensin
        if len(_osm_cache) > _OSM_CACHE_MAX:
            eski = min(_osm_cache, key=lambda k: _osm_cache[k][1])
            del _osm_cache[eski]
    return elements


def _osm_footprint(lat: float, lon: float, to_local):
    """TKGM basarisiz/parselsiz/cok-buyukse ucretsiz yedek -- OpenStreetMap'in
    Overpass API'sinden (apikey GEREKMEZ) tiklanan noktaya en yakin/onu iceren
    building=* poligonunu ceker. NEDEN iyi bir yedek: TKGM parseli ARSA sinirini
    verir (bahce dahil olabilir), OSM 'building' etiketi ise dogrudan binanin
    GERCEK dis hattidir -- footprint-kanalli modele (best_model_fpdrop3.pt,
    footprint'in gevsek/siki OLMASINA karsi zaten dayanikli egitildi, bkz.
    train_model_fpdrop2.py) TKGM'den bile daha temiz bir ipucu olabilir.
    Hizalama 2026-09-14'te Ankara/Cankaya buyuk bina + Kadikoy'de elle
    dogrulandi: OSM poligonu Esri goruntusundeki cati hatlarini pikselde
    birebir takip ediyordu (offset/kayma YOK).
    Basariliysa (poly_local, alan_m2) dondurur, aksi halde None."""
    elements = _osm_elements_getir(lat, lon)
    if not elements:
        return None

    pt = Point(lon, lat)
    adaylar = []
    for el in elements:
        geom = el.get("geometry")
        if not geom or len(geom) < 3:
            continue
        coords = [(g["lon"], g["lat"]) for g in geom]
        if coords[0] != coords[-1]:
            coords.append(coords[0])
        try:
            poly_wgs = ShapelyPolygon(coords)
            if not poly_wgs.is_valid or poly_wgs.area <= 0:
                continue
        except Exception:
            continue
        adaylar.append(poly_wgs)
    if not adaylar:
        return None

    # tiklanan noktayi ICEREN bina varsa o, yoksa en YAKIN bina secilir
    iceren = [p for p in adaylar if p.contains(pt)]
    secilen = iceren[0] if iceren else min(adaylar, key=lambda p: p.distance(pt))

    poly_local = sh_transform(to_local, secilen)
    alan = poly_local.area
    if alan <= 0 or alan > OSM_MAX_ALAN_M2:
        return None
    return poly_local, alan


def _pencere_px_sec(footprint_poly_local) -> int:
    """Footprint (TKGM/OSM) varsa onu KENAR_PAYI_M payla TAM kapsayacak pencere
    piksel boyutunu hesaplar (32'nin katina yuvarlanir -- U-Net'in resnet
    encoder'i 5 asama /32 downsample yaptigi icin girdi boyutu buna bolunebilir
    olmali, aksi halde decoder'in skip-connection concat'i boyut hatasi verir).

    NEDEN gerekli: sabit 64m'lik pencere kucuk/orta bina icin yeterliyken,
    buyuk bir bina (fabrika/depo/kampus) pencereden TASARSA model o binanin
    sadece kucuk bir parcasini goruyordu -- 2026-09-14'te kullanicinin kendi
    testinde acikca gorulen bir sorun (buyuk bir lojistik/depo kompleksinde
    secim dairesi kucuk bir koseyi isaretliyor, m2 ciddi sekilde dusuk
    cikiyordu, 3B onizleme de binanin rastgele kucuk bir parcasini gosteriyordu).
    Model GSD_M=0.5 sabit cozunurlukte egitildi -- bu DEGISMEZ, sadece piksel
    SAYISI (dolayisiyla kapsanan fiziksel alan) buyutuluyor."""
    if footprint_poly_local is None:
        return PX_TABAN
    minx, miny, maxx, maxy = footprint_poly_local.bounds
    genislik_m = max(maxx - minx, maxy - miny) + 2 * KENAR_PAYI_M
    # PX_TABAN'in (128) katina yuvarlanir -- 32 degil: model KAROLARA bolunup
    # calistiriliyor (bkz. _tta_predict_karolu), her karo TAM PX_TABAN boyutunda
    # olmali (egitim boyutuyla birebir ayni -- bkz. asagidaki buyuk not).
    px = math.ceil(genislik_m / GSD_M / PX_TABAN) * PX_TABAN
    return int(min(max(px, PX_TABAN), PX_MAX))


@app.get("/tahmin")
def tahmin(lat: float = Query(...), lon: float = Query(...)):
    is_tr = (TR_BBOX["lat_min"] <= lat <= TR_BBOX["lat_max"]
             and TR_BBOX["lon_min"] <= lon <= TR_BBOX["lon_max"])
    to_local, to_wgs = _local_transformers(lat, lon)  # bu noktaya ozel, GERCEK metre

    parsel_sonuc = _tkgm_parsel(lat, lon, to_local) if is_tr else None
    parsel_bilgi = None
    # Cok buyuk oldugu icin MASK olarak reddedilen TKGM parseli (arsa siniri,
    # cati DEGIL -- modele guvenle veremeyiz) -- ama BOYUTU hala degerli bir
    # ipucu: pencereyi en azindan bu buyuklukte tutarsak model gercek catiyi
    # bulma sansina sahip olur (bkz. asagidaki buyuk not, 2026-09-15 bulgusu).
    buyuk_parsel_boyut_ipucu = None
    if parsel_sonuc is not None:
        poly_local, alan, ozet = parsel_sonuc
        if alan <= TKGM_MAX_ALAN_M2:
            parsel_bilgi = {"ozet": ozet, "parsel_alan_m2": alan}
        else:
            buyuk_parsel_boyut_ipucu = poly_local
            parsel_sonuc = None  # cok buyuk (okul/kampus/tesis) -- konut disi, MASK OLARAK kullanilmayacak

    # TKGM basarisiz/parselsiz/cok-buyukse OSM bina disHatti denenir (bkz.
    # _osm_footprint). BURADA (goruntu cekiminden ONCE, SIRAYLA) yapilmasinin
    # nedeni: pencere BOYUTUNU (bkz. _pencere_px_sec) footprint'in gercek
    # genisligine gore ayarlamamiz icin footprint'i goruntuyu cekmeden ONCE
    # bilmemiz gerekiyor -- yoksa buyuk bir binada kucuk/sabit bir pencereyle
    # goruntu cekilip footprint pencereden TASAR, tam da kullanicinin
    # 2026-09-14'te yakaladigi "secim binanin kucuk bir kosesini isaretliyor"
    # sorunu tekrarlanir. Bedeli: OSM denemesi artik goruntu cekimiyle PARALEL
    # degil, birkac saniye ek gecikme olabilir (Overpass yavassa _OSM_TIMEOUT'a
    # kadar) -- dogruluk icin kabul edilen bir bedel.
    osm_gerekli = is_tr and parsel_sonuc is None
    osm_sonuc = _osm_footprint(lat, lon, to_local) if osm_gerekli else None

    footprint_poly_local = None
    footprint_kaynagi = None  # "tkgm" | "osm" | None
    if parsel_sonuc is not None:
        footprint_poly_local, footprint_kaynagi = parsel_sonuc[0], "tkgm"
    elif osm_sonuc is not None:
        footprint_poly_local, footprint_kaynagi = osm_sonuc[0], "osm"

    # Pencere SADECE gercek (guvenilir, mask olarak da kullanilacak) bir
    # footprint varsa buyutulur -- 2026-09-15'te DENENDI: buyuk-ama-reddedilen
    # TKGM parselini (mask'siz, sadece boyut icin) pencereyi buyutmede
    # kullanmak GERI TEPTI (0.5 m² gibi, oncekinden DAHA KOTU bir sonuc verdi).
    # NEDEN: karolu cikarim (_tta_predict_karolu) SADECE footprint kanali
    # HER karoya konum ipucu verdiginde ise yariyor -- footprint'siz (RGB-only)
    # modelde her 128x128 karo, egitimde gordugu "bina ortada/kadrajda" dagitimindan
    # tamamen farkli, rastgele bir sahne parcasi (otopark, cim, catinin bir
    # kosesi) oluyor, model neredeyse hicbir sey bulamiyor. Bu yuzden footprint
    # YOKSA pencere KASITLI olarak varsayilan (64m) kaliyor -- buyuk-ama-
    # reddedilen bir TKGM parseli varsa bunu SADECE dogru bir uyari
    # dondurmek icin isaretliyoruz (bkz. asagidaki "buyuk_bina_footprintsiz").
    if footprint_poly_local is not None:
        _minx, _miny, _maxx, _maxy = footprint_poly_local.bounds
        cx, cy = (_minx + _maxx) / 2, (_miny + _maxy) / 2
    else:
        cx, cy = 0.0, 0.0  # to_local, (lat,lon)'u zaten (0,0)'a merkezler

    px = _pencere_px_sec(footprint_poly_local)
    win_m = px * GSD_M
    buyuk_bina_footprintsiz = footprint_poly_local is None and buyuk_parsel_boyut_ipucu is not None

    half = win_m / 2
    minx, maxx, miny, maxy = cx - half, cx + half, cy - half, cy + half
    minlon, minlat = to_wgs(minx, miny)
    maxlon, maxlat = to_wgs(maxx, maxy)

    try:
        rgb, dusuk_kalite = _fetch_esri(minlon, minlat, maxlon, maxlat, px)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Uydu görüntüsüne ulaşılamadı: {e}")

    # px<->yerel-metre donusumu -- HER durumda (footprint olsun olmasin) lazim:
    # footprint varsa fp-kanali maskelemek icin, yoksa asagida modelin kendi
    # tahmininin (pred_bin) sekli poligona cevrilirken (bkz. _maske_poligonu).
    transform = Affine(GSD_M, 0, minx, 0, -GSD_M, maxy)

    parsel_poly_wgs = None
    if footprint_poly_local is not None:
        parsel_poly_wgs = [list(to_wgs(vx, vy)) for vx, vy in footprint_poly_local.exterior.coords]

    x_rgb = torch.from_numpy(rgb.astype(np.float32) / 255.0).permute(2, 0, 1).unsqueeze(0).to(_device)

    # 2026-09-14: ILK surumde TKGM parseli (arsa siniri, NL'deki BAG bina ayak
    # izi gibi cataya SIKI oturan bir footprint DEGIL) modele verilince, model
    # verilen siniri neredeyse BIREBIR kopyaliyordu (bkz. test_footprint_inflate.py
    # -- 8m sisirilmis footprint'te tahmin edilen alan gercek catinin 4.3 katina
    # cikiyordu). DUZELTME: best_model_fpdrop2.pt egitiminde footprint'in bir
    # kismi RASTGELE GENISLETILEREK (0.5-10m) verildi -- model artik "footprint
    # gevsek/genis olabilir, icindeki GERCEK catiyi bul" ayrimini ogrendi (ayni
    # testte: 8m sisirilmis footprint'te IoU=0.81, tahmin/gercek alan=1.09x --
    # ARTIK GUVENLI). Bu dayaniklilik footprint'in KAYNAGINI (TKGM parseli VEYA
    # OSM bina disHatti) ayirt etmiyor, ikisine de gecerli. Footprint (TKGM veya
    # OSM) varsa kanal olarak kullaniliyor; hicbiri yoksa footprint'siz moda
    # dusuluyor.
    if footprint_poly_local is not None:
        fp_mask = geometry_mask([footprint_poly_local], out_shape=(px, px), transform=transform, invert=True)
        fp_t = torch.from_numpy(fp_mask.astype(np.float32)).unsqueeze(0).unsqueeze(0).to(_device)
        x = torch.cat([x_rgb, fp_t], dim=1)
        prob = _tta_predict_karolu(_model_fp, x)
        kaynak = "tkgm+model" if footprint_kaynagi == "tkgm" else "osm+model"
    else:
        prob = _tta_predict_karolu(_model_rgb, x_rgb)
        kaynak = "model-rgb-only"

    pred_bin = (prob[0, 0].cpu().numpy() > 0.5)
    pred_bin = _merkez_bilesen(pred_bin) if pred_bin.any() else pred_bin
    alan_m2 = round(float(pred_bin.sum()) * M2_PER_PX, 1)

    # Footprint (TKGM/OSM) YOKSA, haritada/3B onizlemede SOYUT bir daire
    # yerine modelin KENDI tahmininin gercek (dairesel olmayan) dis hattini
    # goster -- bkz. _maske_poligonu notu (2026-09-15, kullanicinin bulgusu).
    if parsel_poly_wgs is None:
        parsel_poly_wgs = _maske_poligonu(pred_bin, transform, to_wgs)

    # 3B onizlemede "dummy" kutu yerine GERCEK uydu fotografi + modelin bulduğu
    # GERCEK cati maskesi gosterilsin diye ikisini de kucuk PNG'ler olarak
    # donduruyoruz (px x px -- buyuk binada 128'den buyuk olabilir, bkz.
    # _pencere_px_sec; JSON'a gomulmesi yine de sorun degil).
    esri_b64 = _png_b64(rgb)
    # RGBA -- ALFA kanali cati maskesi (frontend 'destination-in' ile kirpiyor;
    # duz gri tonlama (alfasiz) kullanilirsa HER piksel opak sayilir, hicbir
    # sey kirpilmaz -- panel dokusu tum kareyi kaplar, bu hataya dusulmustu).
    mask_rgba = np.zeros((*pred_bin.shape, 4), dtype=np.uint8)
    mask_rgba[..., :3] = 255
    mask_rgba[..., 3] = pred_bin.astype(np.uint8) * 255
    mask_b64 = _png_b64(mask_rgba)

    merkez_lon, merkez_lat = to_wgs(cx, cy)
    return {
        "parsel_poligon": parsel_poly_wgs,  # [[lon,lat],...] -- SADECE 3B onizleme/bilgi icin, hesaba GIRMEZ
        # esri_foto/cati_maske TAM OLARAK bu noktada (tiklanan nokta DEGIL,
        # footprint varsa onun bounds-merkezi -- bkz. yukaridaki cx,cy notlari)
        # merkezlenmis bir pencereyi kapsiyor. Frontend'in 3B onizlemede
        # foto/maske ile parsel_poligon'u DOGRU hizalamasi icin (ringToLocal'in
        # merkez referansi olarak) bunu KULLANMALI, parsel_poligon'un kendi
        # bbox-merkezini TAHMIN ETMEMELI -- ikisi HER ZAMAN ayni olmayabilir
        # (orn. footprint'siz modda model, pencerenin tam ortasinda olmayan
        # bir cati bulabilir; 2026-09-15'te bulunup duzeltildi).
        "merkez_lat": merkez_lat,
        "merkez_lon": merkez_lon,
        "esri_foto": esri_b64,      # gercek uydu goruntusu (px x px PNG, data URL) -- 3B onizleme icin
        "cati_maske": mask_b64,     # modelin bulduğu cati maskesi (px x px PNG, data URL) -- panel yerlesimi icin
        "pencere_m": win_m,         # foto/maske kac metrelik bir alani kapsiyor (kare) -- BINAYA GORE DEGISKEN
        "alan_m2": alan_m2,
        "kaynak": kaynak,
        "tr_bolgesi": is_tr,
        "parsel": parsel_bilgi,
        "dusuk_goruntu_kalitesi": dusuk_kalite,  # bkz. _fetch_esri notu -- Esri kaynagi bu bolgede zayifsa True
        "buyuk_bina_footprintsiz": buyuk_bina_footprintsiz,  # TKGM buyuk/guvenilmez parsel buldu AMA
                                                              # OSM'de karsiligi yoktu -- tahmin ozellikle
                                                              # guvenilmez olabilir (bkz. _pencere_px_sec notu)
    }


@app.get("/saglik")
def saglik():
    return {"durum": "ok", "cihaz": str(_device), "modeller_yuklu": _model_rgb is not None}
