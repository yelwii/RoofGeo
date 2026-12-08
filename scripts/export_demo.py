"""Export the Rotterdam pilot to static files for demo/ (stdlib only).

Inputs: the pilot buildings embedded in frontend/solar_map.html. Values come from
the same calculation engine the app uses (backend/app/hesap.py), with the default
building type and exchange rate from backend/parameters.json.

Run from the repository root:  python scripts/export_demo.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app import hesap  # noqa: E402
from app.config import parametreler  # noqa: E402

OUT = ROOT / "demo" / "data"


def pilot_buildings():
    html = (ROOT / "frontend" / "solar_map.html").read_text(encoding="utf-8")
    start = html.index("const DATA=") + len("const DATA=")
    data, _ = json.JSONDecoder().raw_decode(html[start:])
    return data["binalar"]


def ring(points):
    """Round to 6 decimals (about 0.1 m) and drop repeated vertices."""
    out = []
    for lon, lat in points:
        p = [round(lon, 6), round(lat, 6)]
        if not out or out[-1] != p:
            out.append(p)
    if out[0] != out[-1]:
        out.append(out[0])
    return out


def main():
    cfg = parametreler()
    fx = cfg["kur"]["varsayilan"]
    building_type = cfg["varsayilan_bina_tipi"]
    features, total_kwh = [], 0

    for row in pilot_buildings():
        kwp, outline, floors, roof, holes = row[1], row[4], row[6], row[7], row[8]
        r = hesap.detayli_analiz(kwp, building_type, cfg, fx, roof, floors)
        total_kwh += r["uretim_kwh_yil"]
        features.append({
            "type": "Feature",
            "properties": {
                "usable_area_m2": r["kullanilabilir_alan_m2"],
                "kwp": kwp,
                "annual_kwh": r["uretim_kwh_yil"],
            },
            "geometry": {"type": "Polygon",
                         "coordinates": [ring(outline)] + [ring(h) for h in holes or []]},
        })

    summary = {
        "roof_count": len(features),
        "total_annual_mwh": round(total_kwh / 1000),
        "building_type": building_type,
        "parameters_version": cfg["surum"],
        "attribution": "© 3DBAG by tudelft3d and 3DGI (CC BY 4.0), derived extract",
    }

    assert len(features) == len(pilot_buildings()) and total_kwh > 0
    OUT.mkdir(parents=True, exist_ok=True)
    compact = {"ensure_ascii": False, "separators": (",", ":")}
    (OUT / "roofs.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, **compact), encoding="utf-8")
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    size = (OUT / "roofs.geojson").stat().st_size
    assert size < 5_000_000, size
    print(f"{summary['roof_count']} roofs, {summary['total_annual_mwh']} MWh/year, {size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
