"""
ml_service proxy — ML çıkarım servisi ayrı bir süreç (bkz. ml_service/main.py
docstring: torch gibi ağır bağımlılıklar bu backend'e karışmasın diye ayrıldı).
Bu modül tkgm.py/pvgis.py ile AYNI desende: sunucu-sunucu HTTP çağrısı.
"""
from __future__ import annotations
import httpx

_TIMEOUT = 35.0  # buyuk binada (adaptif pencere, bkz. ml_service/main.py >
                  # _pencere_px_sec) TKGM+OSM+Esri+karolu model cikarimi 15-20s
                  # surebiliyor -- frontend'in kendi zaman asimiyla (30s,
                  # bkz. gunes_harita.html > mlTahminGoster) tutarli, ondan
                  # kisa OLMAMALI yoksa backend kullaniciya ulasmadan keser


def cati_tahmin(cfg: dict, lat: float, lon: float) -> dict:
    ml_cfg = cfg.get("ml_servisi", {})
    if not ml_cfg.get("aktif"):
        raise RuntimeError("ML servisi kapalı (parametreler.json > ml_servisi.aktif).")
    r = httpx.get(ml_cfg["api"], params={"lat": lat, "lon": lon}, timeout=_TIMEOUT)
    r.raise_for_status()
    return r.json()
