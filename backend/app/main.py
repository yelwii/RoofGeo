"""
Çatı Güneş Potansiyeli — Hesap & Entegrasyon Servisi (FastAPI)

Uç noktalar:
  GET  /saglik                      -> servis durumu
  GET  /config                      -> parametre tablosu (frontend bunu çeker)
  GET  /kur                         -> güncel USD/TRY (önbellekli)
  POST /hesapla                     -> bina listesi -> üretim/tasarruf/geri ödeme + toplam
  GET  /idari/ilce?ilId=..          -> TKGM ilçe listesi (proxy)
  GET  /idari/mahalle?ilceId=..     -> TKGM mahalle listesi (proxy)
  GET  /parsel/koordinat?lat=..&lon=..          -> TKGM parsel (proxy)
  GET  /parsel/adres?mahalleId=..&ada=..&parsel=.. -> TKGM parsel (proxy)
  GET  /uretim/ozgul?lat=..&lon=..&egim=..&azimut=.. -> PVGIS özgül verim (proxy)
  GET  /cati/tahmin?lat=..&lon=..   -> ML servisinden çatı alanı tahmini (proxy;
                                        pilot veri setinde kayıtlı olmayan / TR'deki
                                        binalar için, bkz. ml_service/main.py)

Çalıştırma:  uvicorn app.main:app --reload  (backend/ klasöründen)
Otomatik dokümantasyon:  http://localhost:8000/docs
"""
from __future__ import annotations
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
import httpx

from .config import parametreler
from .modeller import HesapIstegi, AnalizIstegi, Saglik
from . import hesap, kur as kur_mod, tkgm, pvgis, ml as ml_mod

app = FastAPI(
    title="Çatı Güneş Potansiyeli — Hesap & Entegrasyon Servisi",
    version="1.0",
    description="Çatı GES karar destek sistemi backend'i.",
)

# CORS: demoda her origin açık. ÜRETİMDE yalnızca frontend adres(ler)ine daraltın.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/saglik", response_model=Saglik, tags=["servis"])
def saglik():
    cfg = parametreler()
    return Saglik(surum=cfg["surum"], parametre_guncelleme=cfg["guncelleme"])


@app.get("/config", tags=["servis"])
def config():
    """Parametre tablosunu döndürür — TEK doğru kaynak. Frontend bunu çekip
    kendi hesabında kullanır; fiyat güncellemesi tek yerden yayılır."""
    return parametreler()


@app.get("/kur", tags=["servis"])
def kur():
    return kur_mod.kur_getir(parametreler())


@app.post("/hesapla", tags=["hesap"])
def hesapla(istek: HesapIstegi):
    """Bina listesini (kWp + tip) alır; her bina için üretim/tasarruf/CO2/basit
    geri ödeme + toplamları döndürür (hafif). Durumsuz — yatay ölçeklenir."""
    cfg = parametreler()
    k = istek.kur if istek.kur else kur_mod.kur_getir(cfg)["kur"]
    binalar = [b.model_dump() for b in istek.binalar]
    sonuc = hesap.hesapla_liste(binalar, cfg, k, istek.bina_tipi_varsayilan)
    sonuc["kur"] = round(k, 2)
    sonuc["parametre_surum"] = cfg["surum"]
    return sonuc


@app.post("/analiz", tags=["hesap"])
def analiz(istek: AnalizIstegi):
    """Tek bina için tam 25 yıllık finansal analiz: NPV, IRR, LCOE, basit ve
    gerçekçi (iskontolu) geri ödeme. 'Mülk sahibi raporu' katmanı.
    POST + body (GET değil): cati iç içe liste, query string'e sığmıyor."""
    cfg = parametreler()
    k = istek.kur if istek.kur else kur_mod.kur_getir(cfg)["kur"]
    sonuc = hesap.detayli_analiz(istek.kwp, istek.bina_tipi, cfg, k, istek.cati, istek.kat)
    sonuc["kur"] = round(k, 2)
    sonuc["parametre_surum"] = cfg["surum"]
    return sonuc


# ---- TKGM proxy (sunucu tarafı; tarayıcı CORS'unu aşar) ----
def _tkgm_acik(cfg):
    if not cfg.get("tkgm", {}).get("aktif"):
        raise HTTPException(status_code=503, detail="TKGM sorgusu kapalı (parametreler.json).")


@app.get("/idari/il", tags=["tkgm"])
def idari_il():
    """TKGM il listesi (İÇ id + ad). ilçe sorgusu bu iç id'yi ister (plaka değil)."""
    cfg = parametreler(); _tkgm_acik(cfg)
    try:
        return tkgm.il_listesi(cfg)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"TKGM'ye ulaşılamadı: {e}")


@app.get("/idari/ilce", tags=["tkgm"])
def idari_ilce(ilId: str = Query(...)):
    cfg = parametreler(); _tkgm_acik(cfg)
    try:
        return tkgm.ilce_listesi(cfg, ilId)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"TKGM'ye ulaşılamadı: {e}")


@app.get("/idari/mahalle", tags=["tkgm"])
def idari_mahalle(ilceId: str = Query(...)):
    cfg = parametreler(); _tkgm_acik(cfg)
    try:
        return tkgm.mahalle_listesi(cfg, ilceId)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"TKGM'ye ulaşılamadı: {e}")


@app.get("/parsel/koordinat", tags=["tkgm"])
def parsel_koordinat(lat: float = Query(...), lon: float = Query(...)):
    cfg = parametreler(); _tkgm_acik(cfg)
    try:
        return tkgm.parsel_koordinat(cfg, lat, lon)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"TKGM'ye ulaşılamadı: {e}")


@app.get("/parsel/adres", tags=["tkgm"])
def parsel_adres(mahalleId: str = Query(...), ada: str = Query(...), parsel: str = Query(...)):
    cfg = parametreler(); _tkgm_acik(cfg)
    try:
        return tkgm.parsel_adres(cfg, mahalleId, ada, parsel)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"TKGM'ye ulaşılamadı: {e}")


# ---- Altlık harita tile-proxy ----
# NEDEN: Kurum ağı dış tile sunucularını (ör. arcgisonline) tarayıcıdan bloklayabilir;
# harita siyah kalır. Tile'ı SUNUCUDAN çekip tarayıcıya iletiriz. Böylece kurum ağının
# erişebildiği resmi kaynak (HGM/TÜCBS/TKGM) veya Esri, güvenlik politikasına takılmadan gelir.
# Upstream şablonları parametreler.json > basemap.upstreamlar içinde ({z}/{x}/{y}).
_TILE_CACHE: dict = {}          # basit bellek-içi önbellek (anahtar -> (bytes, content_type))
_TILE_CACHE_MAX = 4000

@app.get("/altlik/{z}/{x}/{y}", tags=["altlik"])
def altlik(z: int, x: int, y: int, k: str = Query("uydu")):
    cfg = parametreler()
    bm = cfg.get("basemap", {}) or {}
    ups = bm.get("upstreamlar", {}) or {}
    sablon = ups.get(k)
    if not sablon:
        raise HTTPException(status_code=404, detail=f"Bilinmeyen altlık anahtarı: {k}")
    if not str(sablon).strip():
        # HGM gibi anahtar/adres henüz doldurulmamış kaynak
        raise HTTPException(status_code=503,
            detail=f"'{k}' altlık adresi tanımlı değil. api.harita.gov.tr'den alınan HGM ATLAS "
                   f"tile adresini + apikey'i backend/parametreler.json > basemap içine yazın.")
    ck = (k, z, x, y)
    hit = _TILE_CACHE.get(ck)
    if hit:
        return Response(content=hit[0], media_type=hit[1])
    apikey = str(bm.get("apikey", "") or "")
    url = (str(sablon).replace("{z}", str(z)).replace("{x}", str(x)).replace("{y}", str(y))
                 .replace("{s}", "a").replace("{apikey}", apikey))
    # İsteğe bağlı: apikey header ile de gönderilebilir (HGM ATLAS sözleşmesine göre)
    hdrs = {"User-Agent": "GES-Altlik/1.0", "Accept": "*/*"}
    hk = bm.get("apikey_header")
    if hk and apikey:
        hdrs[hk] = apikey
    try:
        r = httpx.get(url, timeout=15, headers=hdrs)
        r.raise_for_status()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Altlık kaynağına ulaşılamadı: {e}")
    ct = r.headers.get("content-type", "image/png")
    if len(_TILE_CACHE) < _TILE_CACHE_MAX:
        _TILE_CACHE[ck] = (r.content, ct)
    return Response(content=r.content, media_type=ct,
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/uretim/ozgul", tags=["uretim"])
def uretim_ozgul(lat: float = Query(...), lon: float = Query(...),
                 egim: float = Query(None), azimut: float = Query(0.0)):
    """PVGIS özgül verim (kWh/kWp·yıl, NET). egim verilmezse PVGIS optimal açıyı
    seçer (DSM öncesi varsayım); DSM gelince her çatının gerçek eğim/azimutuyla çağrılır."""
    return pvgis.ozgul_verim(parametreler(), lat, lon, egim, azimut)


@app.get("/cati/tahmin", tags=["ml"])
def cati_tahmin(lat: float = Query(...), lon: float = Query(...)):
    """Pilot veri setinde kayıtlı olmayan bir konum için (özellikle TR) çatı alanı
    tahmini — ml_service'e (ayrı süreç, bkz. ml_service/main.py) proxy yapar.
    Dönen 'alan_m2' frontend'de kwp'ye çevrilir (panel.m2_per_kwp/kullanilabilir_oran)."""
    try:
        return ml_mod.cati_tahmin(parametreler(), lat, lon)
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=502, detail=f"ML servisi hata döndürdü: {e}")
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"ML servisine ulaşılamadı: {e}")
