"""
Parametre (config) yükleyici.

Tüm hesap parametreleri backend/parametreler.json içinde tutulur — TEK doğru
kaynak. Fiyat/tarife değişince yalnızca o dosya güncellenir; kod değişmez.
Frontend de bu dosyayı /config uç noktasından çekebilir (böylece iki yerde
parametre tutmak gerekmez).
"""
from __future__ import annotations
import json
import os
import threading

# parametreler.json, backend/ kökünde (bu dosyanın iki üst klasörü)
_KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_YOL = os.path.join(_KOK, "parametreler.json")

_kilit = threading.Lock()
_cache = {"mtime": None, "veri": None}


def parametreler() -> dict:
    """parametreler.json'u döndürür. Dosya diskte değişmişse otomatik yeniden okur
    (sunucuyu yeniden başlatmadan fiyat güncellemek için)."""
    with _kilit:
        try:
            mtime = os.path.getmtime(_YOL)
        except OSError:
            mtime = None
        if _cache["veri"] is None or mtime != _cache["mtime"]:
            with open(_YOL, "r", encoding="utf-8") as f:
                _cache["veri"] = json.load(f)
            _cache["mtime"] = mtime
        return _cache["veri"]
