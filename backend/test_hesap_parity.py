"""
Hesap motoru parite testi — Python (hesap.py) ile solar_map.html'in JS motoru
AYNI sonucu vermeli. Frontend/backend izolasyonu bu testi gecmeden yapilmamali:
sayilar degisirse kullanici icin yanlis rakam demektir.

Calistirma (proje kokunde): python backend/test_hesap_parity.py
Onkosul: node kurulu. Cati ornekleri bag3d_data.json'da (3DBAG'den turetilmis, CC BY 4.0).
"""
import json
import subprocess
import sys
import os

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(KOK, "backend"))
from app import hesap
from app.config import parametreler

TOLERANS = 0.001  # %0.1 — kalan fark yalnizca basit_geri'nin 1-ondalik yuvarlamasindan


def main():
    betik = os.path.join(KOK, "backend", "parity_test.js")
    js = json.loads(subprocess.run(["node", betik], capture_output=True, check=True,
                                   encoding="utf-8").stdout)
    cfg = parametreler()
    KUR = 48.0

    hata = []
    for j in js:
        r = hesap.hesapla_bina(j["kwp"], j["tip"], cfg, KUR, j.get("cati"), j.get("kat"))
        for alan_py, alan_js in [("uretim_kwh_yil", "kwh"), ("tasarruf_tl_yil", "tl")]:
            fark = abs(r[alan_py] - j[alan_js]) / max(1, abs(j[alan_js]))
            if fark > TOLERANS:
                hata.append(f"{j['id']}: hesapla_bina.{alan_py} py={r[alan_py]} js={j[alan_js]} fark={fark:.4f}")

        d = hesap.detayli_analiz(j["kwp"], j["tip"], cfg, KUR, j.get("cati"), j.get("kat"))
        jd = j["detay"]
        eslesmeler = [("npv_tl", "npv"), ("capex_tl", "capex"), ("irr_reel", "irr"),
                      ("lcoe_tl_kwh", "lcoe"), ("teknik_kwp", "kwp")]
        for alan_py, alan_js in eslesmeler:
            pv, jv = d[alan_py], jd[alan_js]
            if pv is None or jv is None:
                if (pv is None) != (jv is None):
                    hata.append(f"{j['id']}: {alan_py} biri None digeri degil (py={pv} js={jv})")
                continue
            fark = abs(pv - jv) / max(1, abs(jv))
            if fark > TOLERANS:
                hata.append(f"{j['id']}: detayli_analiz.{alan_py} py={pv} js={jv} fark={fark:.4f}")
        # basit_geri_odeme_yil: JS ondalikli, Python 1 haneye yuvarli -> raw JS'i de yuvarlayip kiyasla
        basit_py, basit_js = d["basit_geri_odeme_yil"], jd["basit"]
        if basit_py is not None and basit_js is not None and round(basit_js, 1) != basit_py:
            hata.append(f"{j['id']}: basit_geri_odeme_yil py={basit_py} js(yuvarli)={round(basit_js,1)}")
        # lisans uyarisi
        if d["lisans_uyari_kwp"] != jd["lisansUyari"]:
            hata.append(f"{j['id']}: lisans_uyari_kwp py={d['lisans_uyari_kwp']} js={jd['lisansUyari']}")

    if hata:
        print(f"PARITE BASARISIZ ({len(hata)} fark):")
        for h in hata:
            print(" -", h)
        sys.exit(1)
    print(f"PARITE OK — {len(js)} test senaryosu, Python==JS (tolerans %{TOLERANS*100}).")


if __name__ == "__main__":
    main()
