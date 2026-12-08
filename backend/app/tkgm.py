"""
TKGM MEGSIS proxy — ada/parsel ve idari birim sorguları.

KRİTİK MİMARİ NOKTA: Bu sorgular tarayıcıdan DEĞİL, buradan (sunucudan) yapılır.
Tarayıcı file:// veya farklı origin'den TKGM'ye gidince CORS'a takılır; sunucu-
sunucu çağrıda böyle bir kısıt yoktur. Ayrıca kurum ağı erişimi, hız sınırı ve
gelecekte yetkilendirme tek noktada (burada) yönetilir.

Not: Uç nokta adresleri parametreler.json > tkgm içinde. Kurum kendi iç
servisini kullanacaksa yalnızca o adresleri değiştirir.
"""
from __future__ import annotations
import httpx

_TIMEOUT = 15.0


def _get_json(url: str):
    r = httpx.get(url, timeout=_TIMEOUT, headers={"Accept": "application/json"})
    r.raise_for_status()
    return r.json()


def _il_kodu(il_id) -> str:
    """'01' -> '1'. TKGM plaka kodunu sıfır dolgusuz ister; İstanbul=34 zaten çalışıyor."""
    try:
        return str(int(str(il_id).strip()))
    except (ValueError, TypeError):
        return str(il_id)


def il_listesi(cfg: dict):
    # TKGM ilListe -> iller (İÇ id + ad). ilceListe bu İÇ id'yi ister (plaka DEĞİL).
    url = cfg["tkgm"]["il_api"]
    return _get_json(url)


def ilce_listesi(cfg: dict, il_id: str):
    # DİKKAT: il_id burada TKGM'nin İÇ il id'sidir (ilListe'den gelir), plaka değil.
    url = cfg["tkgm"]["ilce_api"].replace("{ilId}", str(il_id))
    return _get_json(url)


def mahalle_listesi(cfg: dict, ilce_id: str):
    url = cfg["tkgm"]["mahalle_api"].replace("{ilceId}", str(ilce_id))
    return _get_json(url)


def parsel_koordinat(cfg: dict, lat: float, lon: float):
    url = (cfg["tkgm"]["parsel_koordinat_api"]
           .replace("{lat}", f"{lat:.7f}")
           .replace("{lon}", f"{lon:.7f}"))
    return _get_json(url)


def parsel_adres(cfg: dict, mahalle_id: str, ada: str, parsel: str):
    url = (cfg["tkgm"]["parsel_no_api"]
           .replace("{mahalleId}", str(mahalle_id))
           .replace("{ada}", str(ada))
           .replace("{parsel}", str(parsel)))
    return _get_json(url)
