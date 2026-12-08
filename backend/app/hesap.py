"""
Hesap motoru — çatı GES üretim / tasarruf / geri ödeme + tam finansal analiz.

Frontend (gunes_harita.html) ile BİRE BİR aynı metodoloji. Ayrıntı ve kaynaklar:
  ../maliyet_modeli.md  ve  ../catigeshesaplamametodolojisi.md

İki katman:
  hesapla_bina()  -> hafif: üretim, yıl-1 tasarruf, basit geri ödeme, öz yeterlilik
                     (harita/toplam için; hızlı)
  detayli_analiz()-> ağır: 25 yıl reel nakit akışı -> NPV, IRR, LCOE,
                     iskontolu geri ödeme (tek bina "mülk sahibi raporu" için)

Durumsuz (stateless) — global durum yok, yatay ölçeklenir.

Çatı-düzlemi bazlı üretim (pvgis_tablo.js taşıması): `cati` verilirse (bkz.
_net_verim_bina), her düzlemin gerçek eğim/azimutuna göre PVGIS tablosundan
okunan verim kullanılır; verilmezse (veya tablo yoksa) düz varsayılan verim
kullanılır — eskiden yalnızca gunes_harita.html'in JS'inde vardı, izolasyon
için buraya (backend) birebir taşındı.
"""
from __future__ import annotations
import json
import os
import threading
from typing import Optional


# ---------- pvgis_tablo.js (eğim×yön verim tablosu) ----------
_TABLO_YOLU = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "pvgis_tablo.js",
)
_tablo_kilit = threading.Lock()
_tablo_cache = {"veri": None, "denendi": False}


def pvgis_tablosu() -> Optional[dict]:
    """pvgis_tablo.js'i ('window.GES_PVGIS_TABLO={...};') ayrıştırıp döndürür.
    Dosya yoksa None (çağıran düz varsayılana düşer)."""
    with _tablo_kilit:
        if not _tablo_cache["denendi"]:
            _tablo_cache["denendi"] = True
            try:
                txt = open(_TABLO_YOLU, encoding="utf-8").read()
                i = txt.index("=")
                j = txt.rindex(";")
                _tablo_cache["veri"] = json.loads(txt[i + 1:j])
            except Exception:
                _tablo_cache["veri"] = None
        return _tablo_cache["veri"]


def _tablo_oku(T: dict, tilt: float, az: float) -> float:
    """gunes_harita.html:tabloOku ile birebir aynı mantık (grid'e en yakın hücre)."""
    ts, zs = T.get("tilt_step", 10), T.get("az_step", 30)
    t = max(0, min(T.get("tilt_max", 60), round(tilt / ts) * ts))
    z = (round(az / zs) * zs) % 360
    v = T["grid"].get(f"{t}_{z}")
    if v is None:
        v = T["grid"].get(f"{t}_0")
    return v if v is not None else T.get("opt", 0)


def _net_verim_bina(cati: Optional[list], net_verim_duz: float) -> float:
    """gunes_harita.html:netVerimBina ile birebir aynı mantık.
    cati = [duz_oran, [[egim, azimut, alan_m2], ...]] (bkz. build_3dbag_data.py).
    Düz kısım PVGIS optimal verimi, eğik düzlemler kendi eğim/azimutlarının
    tablo değerini (alan-ağırlıklı ortalama) kullanır."""
    T = pvgis_tablosu()
    if not T or not cati:
        return net_verim_duz
    duz_oran, sl = cati[0], (cati[1] or [])
    y_opt = T.get("opt", net_verim_duz)
    alan_toplam = alan_agirlikli = 0.0
    for egim, azimut, alan in sl:
        alan_toplam += alan
        alan_agirlikli += alan * _tablo_oku(T, egim, azimut)
    y_egik = (alan_agirlikli / alan_toplam) if alan_toplam > 0 else y_opt
    return duz_oran * y_opt + (1 - duz_oran) * y_egik


# ---------- yardımcılar ----------
def maliyet_kwp(kwp: float, kur: float, kademeler: list) -> float:
    for k in kademeler:
        if kwp <= k["max_kwp"]:
            return k["donanim_usd"] * kur + k["yerel_tl"]
    son = kademeler[-1]
    return son["donanim_usd"] * kur + son["yerel_tl"]


def _uretim(kwp: float, cfg: dict, cati: Optional[list] = None) -> float:
    U = cfg["uretim"]
    # gunes_harita.html'in canlı PVGIS override'ı (netVerim()._net_override) ile aynı fikir:
    # pilot merkezi için gerçek PVGIS-optimal (NET) verim varsa jenerik config varsayılanı
    # yerine onu kullan — tablo zaten bu değeri taşıyor (build_pvgis_table.py'nin "opt"'u),
    # ayrı bir canlı çağrı gerekmiyor.
    T = pvgis_tablosu()
    net_verim_duz = T["opt"] if T and T.get("opt") else U["ozgul_verim_kwh_kwp"] * U["performans_orani"]
    net_verim = _net_verim_bina(cati, net_verim_duz) if cati is not None else net_verim_duz
    return kwp * net_verim * U["egim_azimut_carpani"]


def _tuketim(kwp: float, T: dict, cfg: dict, kat: Optional[int] = None) -> float:
    P = cfg["panel"]
    alan = kwp * P["m2_per_kwp"]
    taban = alan / P["kullanilabilir_oran"]
    return taban * (kat or cfg["varsayilan_kat_sayisi"]) * T["tuketim_kwh_m2"]


def _tip(cfg: dict, tip_key: str) -> dict:
    return cfg["bina_tipleri"].get(tip_key) or cfg["bina_tipleri"][cfg["varsayilan_bina_tipi"]]


def _esz(T: dict) -> float:
    return T.get("eszamanlilik", 1.0)


def irr_bul(cfs: list) -> Optional[float]:
    """Bisection ile IRR. Kök yoksa None."""
    def f(r):
        return sum(cf / (1 + r) ** t for t, cf in enumerate(cfs))
    lo, hi = -0.9, 2.0
    flo, fhi = f(lo), f(hi)
    if flo * fhi > 0:
        return None
    for _ in range(100):
        mid = (lo + hi) / 2
        fm = f(mid)
        if abs(fm) < 1:
            return mid
        if flo * fm < 0:
            hi = mid
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


# ---------- hafif hesap (harita/toplam) ----------
def hesapla_bina(kwp: float, tip_key: str, cfg: dict, kur: float,
                  cati: Optional[list] = None, kat: Optional[int] = None) -> dict:
    T = _tip(cfg, tip_key)
    fin = cfg["finansal"]
    uretim = _uretim(kwp, cfg, cati)
    tuketim = _tuketim(kwp, T, cfg, kat)
    oz = min(uretim, tuketim * _esz(T))
    fazla = max(0.0, uretim - oz)
    tasarruf = oz * T["tarife_tl_kwh"] + fazla * cfg["sebekeye_satis_tl_kwh"]
    capex = kwp * maliyet_kwp(kwp, kur, cfg["maliyet_kademeleri"])
    bakim = capex * fin["om_orani_yillik"]
    geri = capex / (tasarruf - bakim) if tasarruf > bakim else 99.0
    return {
        "kwp": round(kwp, 2),
        "bina_tipi": tip_key if tip_key in cfg["bina_tipleri"] else cfg["varsayilan_bina_tipi"],
        "kullanilabilir_alan_m2": round(kwp * cfg["panel"]["m2_per_kwp"], 1),
        "uretim_kwh_yil": round(uretim),
        "tasarruf_tl_yil": round(tasarruf),
        "co2_ton_yil": round(uretim * cfg["emisyon_faktoru_kg_kwh"] / 1000.0, 2),
        "capex_tl": round(capex),
        "basit_geri_odeme_yil": round(geri, 1),
        "yillik_tuketim_kwh": round(tuketim),
        "karsilama_orani": round(min(uretim, tuketim) / tuketim, 3) if tuketim > 0 else 0,
    }


# ---------- ağır analiz (tek bina raporu) ----------
def detayli_analiz(kwp: float, tip_key: str, cfg: dict, kur: float,
                    cati: Optional[list] = None, kat: Optional[int] = None) -> dict:
    T = _tip(cfg, tip_key)
    fin = cfg["finansal"]
    # Mesken lisans sınırı (25 kW) yalnızca BİLGİ AMAÇLI bir uyarı; gücü kırpmaz
    # (gunes_harita.html:detayliHesap ile birebir — "lisansUyari" hesaba katılmaz).
    lisans_uyari = (fin.get("azami_kwp_mesken")
                    if tip_key == "konut" and fin.get("azami_kwp_mesken") and kwp > fin["azami_kwp_mesken"]
                    else None)

    uretim1 = _uretim(kwp, cfg, cati)
    tuketim = _tuketim(kwp, T, cfg, kat)
    oz1 = min(uretim1, tuketim * _esz(T))
    tasarruf_yil1 = oz1 * T["tarife_tl_kwh"] + max(0.0, uretim1 - oz1) * cfg["sebekeye_satis_tl_kwh"]
    capex = kwp * maliyet_kwp(kwp, kur, cfg["maliyet_kademeleri"])
    d = fin["iskonto_orani_reel"]
    g = fin["elektrik_artis_reel"]
    N = fin["omur_yil"]

    cfs = [-capex]
    npv = -capex
    disc_cum = -capex
    geri = None
    basit = None
    lcoe_num = capex
    lcoe_den = 0.0
    for t in range(1, N + 1):
        if t == 1:
            degr = 1 - fin["degradasyon_ilk_yil"]
        else:
            degr = 1 - fin["degradasyon_ilk_yil"] - fin["degradasyon_yillik"] * (t - 1)
        uret = uretim1 * max(0.0, degr)
        oz = min(uret, tuketim * _esz(T))
        fazla = max(0.0, uret - oz)
        fayda = (oz * T["tarife_tl_kwh"] + fazla * cfg["sebekeye_satis_tl_kwh"]) * (1 + g) ** (t - 1)
        gider = capex * fin["om_orani_yillik"]
        if t == fin["invertor_degisim_yil"]:
            gider += capex * fin["invertor_maliyet_orani"]
        cf = fayda - gider
        cfs.append(cf)
        disc = cf / (1 + d) ** t
        npv += disc
        if t == 1:
            basit = capex / (fayda - gider) if (fayda - gider) > 0 else 99.0
        if geri is None:
            disc_cum += disc
            if disc_cum >= 0:
                geri = t
        lcoe_num += gider / (1 + d) ** t
        lcoe_den += uret / (1 + d) ** t

    irr = irr_bul(cfs)
    return {
        "kurulabilir_kwp": round(kwp, 2),
        "teknik_kwp": round(kwp, 2),
        "lisans_uyari_kwp": lisans_uyari,
        "kullanilabilir_alan_m2": round(kwp * cfg["panel"]["m2_per_kwp"], 1),
        "co2_ton_yil": round(uretim1 * cfg["emisyon_faktoru_kg_kwh"] / 1000.0, 2),
        "karsilama_orani": round(min(uretim1, tuketim) / tuketim, 3) if tuketim > 0 else 0,
        "tasarruf_yil1_tl": round(tasarruf_yil1),
        "uretim_kwh_yil": round(uretim1),
        "yillik_tuketim_kwh": round(tuketim),
        "capex_tl": round(capex),
        "basit_geri_odeme_yil": round(basit, 1) if basit is not None else None,
        "gercekci_geri_odeme_yil": geri if geri is not None else f">{N}",
        "npv_tl": round(npv),
        "irr_reel": round(irr, 4) if irr is not None else None,
        "lcoe_tl_kwh": round(lcoe_num / lcoe_den, 3) if lcoe_den > 0 else None,
        "sebeke_fiyat_tl_kwh": T["tarife_tl_kwh"],
        "omur_yil": N,
    }


def hesapla_liste(binalar: list, cfg: dict, kur: float, varsayilan_tip: Optional[str] = None) -> dict:
    vt = varsayilan_tip or cfg["varsayilan_bina_tipi"]
    sonuclar = []
    t_kwp = t_kwh = t_tl = t_co2 = 0.0
    for b in binalar:
        tip = b.get("bina_tipi") or vt
        r = hesapla_bina(float(b["kwp"]), tip, cfg, kur, b.get("cati"), b.get("kat"))
        if b.get("id") is not None:
            r["id"] = b["id"]
        sonuclar.append(r)
        t_kwp += r["kwp"]
        t_kwh += r["uretim_kwh_yil"]
        t_tl += r["tasarruf_tl_yil"]
        t_co2 += r["co2_ton_yil"]
    return {
        "binalar": sonuclar,
        "toplam": {
            "bina": len(sonuclar),
            "kurulabilir_mwp": round(t_kwp / 1000, 2),
            "uretim_gwh_yil": round(t_kwh / 1e6, 2),
            "tasarruf_mn_tl_yil": round(t_tl / 1e6, 1),
            "co2_ton_yil": round(t_co2),
        },
    }
