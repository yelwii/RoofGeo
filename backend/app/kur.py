"""
USD/TRY kuru — sunucu tarafında çekilir, önbelleğe alınır.

Neden sunucuda? (1) Tarayıcı yerine tek bir yerden çekilir, dış API az yüklenir.
(2) Önbellek sayesinde 3M kullanıcı olsa bile dış API'ye saatte bir gidilir.
(3) Kurum ağı dış API'yi bloklarsa yalnızca burada bir kez fark edilir ve
    config'deki varsayılana düşülür.
Kaynak: Frankfurter (ECB verisi, ücretsiz, anahtarsız).
"""
from __future__ import annotations
import time
import httpx

_cache = {"deger": None, "ts": 0.0, "kaynak": "yok"}


def kur_getir(cfg: dict) -> dict:
    """{'kur': float, 'kaynak': str} döndürür. Önbellek süresi dolmadıysa
    önbellekten, dolduysa dış API'den; API başarısızsa config varsayılanından."""
    kcfg = cfg["kur"]
    ttl = kcfg.get("onbellek_saniye", 3600)
    simdi = time.time()

    if _cache["deger"] is not None and (simdi - _cache["ts"]) < ttl:
        return {"kur": _cache["deger"], "kaynak": _cache["kaynak"] + " (önbellek)"}

    try:
        r = httpx.get(kcfg["kaynak_api"], timeout=10.0, follow_redirects=True)
        r.raise_for_status()
        v = r.json().get("rates", {}).get("TRY")
        if v and v > 0:
            _cache.update(deger=float(v), ts=simdi, kaynak="canlı · ECB")
            return {"kur": float(v), "kaynak": "canlı · ECB"}
        raise ValueError("TRY yok")
    except Exception:
        varsayilan = float(kcfg["varsayilan"])
        # Önbellekte eski bir canlı değer varsa onu koru, yoksa varsayılan
        if _cache["deger"] is not None:
            return {"kur": _cache["deger"], "kaynak": _cache["kaynak"] + " (eski)"}
        return {"kur": varsayilan, "kaynak": "varsayılan (çevrimdışı)"}
