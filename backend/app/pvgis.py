"""
PVGIS proxy (opsiyonel) — konuma/eğime göre özgül verim (kWh/kWp·yıl).

Şu an config'te aktif:false; hesap sabit özgül verim kullanıyor. DSM gelip her
çatının gerçek eğim/azimutu çıkınca burası devreye alınır: konum + eğim + azimut
-> PVGIS'ten o çatıya özgü yıllık üretim. Böylece üretim (ve geri ödeme) her
binada gerçek değerle farklılaşır.

PVGIS: Avrupa Komisyonu JRC, ücretsiz, anahtarsız.
"""
from __future__ import annotations
import httpx

_TIMEOUT = 20.0


def ozgul_verim(cfg: dict, lat: float, lon: float, egim: float = 30.0, azimut: float = 0.0) -> dict:
    """PVGIS PVcalc'tan 1 kWp'lik sistemin yıllık üretimini (kWh/kWp) döndürür.
    azimut: 0=güney, -90=doğu, 90=batı (PVGIS 'aspect' tanımı).
    Başarısızsa config varsayılanına düşer."""
    varsayilan = cfg["uretim"]["ozgul_verim_kwh_kwp"]
    if not cfg.get("pvgis", {}).get("aktif"):
        return {"ozgul_verim_kwh_kwp": varsayilan, "net": False, "kaynak": "varsayılan (PVGIS kapalı)"}
    # DSM/gerçek eğim gelene kadar OPTİMAL açı varsayımı: optimalangles=1 PVGIS'e
    # o konum için en iyi eğim+yönü seçtirir. loss=14 -> E_y NET (sistem kayıpları dahil).
    optimal = (egim is None)
    try:
        params = {"lat": lat, "lon": lon, "peakpower": 1, "loss": 14, "outputformat": "json"}
        if optimal:
            params["optimalangles"] = 1
        else:
            params["angle"] = egim
            params["aspect"] = azimut
        r = httpx.get(cfg["pvgis"]["api"], params=params, timeout=_TIMEOUT)
        r.raise_for_status()
        out = r.json()["outputs"]
        yil = out["totals"]["fixed"]["E_y"]            # kWh/yıl · 1 kWp (NET)
        aci = out.get("inputs", {}).get("mounting_system", {}).get("fixed", {}).get("slope", {}).get("value")
        return {"ozgul_verim_kwh_kwp": round(yil), "net": True,
                "optimal_egim": aci, "kaynak": "canlı · PVGIS"}
    except Exception:
        return {"ozgul_verim_kwh_kwp": varsayilan, "net": False, "kaynak": "varsayılan (PVGIS'e ulaşılamadı)"}
