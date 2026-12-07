"""Export compact, browser-ready data for the dashboard (dashboard/data/).

points.json       violations with establishment coordinates (column arrays, EPSG:4326 for display;
                  KDE is computed in the browser in EPSG:32618 metres)
establishments.json  one row per establishment (all, coordinates optional)
inspections.json  inspections with coordinates and zero-violation flag
texts/bucket_k.json.gz  original violation text, grouped by establishment index modulo 64 (lazy-loaded)
boundary.geojson  Suffolk County boundary (ArcGIS source), simplified for web display
"""
from __future__ import annotations

import gzip
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer
from shapely.geometry import shape, mapping

TO_UTM = Transformer.from_crs("EPSG:4326", "EPSG:32618", always_xy=True)
TO_LL = Transformer.from_crs("EPSG:32618", "EPSG:4326", always_xy=True)
KDE_CELL_M = 250.0
KDE_PAD_M = 1500.0

ROOT = Path(__file__).resolve().parents[1]
ANA = ROOT / "data" / "analysis"
RES = ANA / "results"
OUT = ROOT / "dashboard" / "data"
EPOCH = pd.Timestamp("2011-01-01")
CAT_ORDER = ["Equipment sanitation", "Facility maintenance", "Temperature control", "Employee hygiene",
             "Administrative compliance", "Food storage", "Chemical safety", "Cross-contamination",
             "Allergen compliance", "Waste management", "Pest prevention", "Flies and other insects",
             "Rodents", "Cockroaches", "Pesticide application", "Unclassified"]
PEST_ORDER = ["observed_pest_activity", "conducive_condition", "preventive_deficiency", "pesticide_misuse"]
TEXT_MAX = 20000  # source text max is ~6,700 chars; no truncation
LAYER_NAMES = {2016: "Restaurant_Violation_Details_2016", 2017: "RestaurantViolation2017", 2018: "RestaurantViolations2018",
               2019: "RestaurantViolation2019", 2020: "RestaurantViolations2020", 2021: "Restaurant_Violations_2021",
               2022: "Restaurant_Violations_2022", 2023: "Restaurant_Violations_2023", 2024: "RestaurantViolations2024",
               2025: "RestaurantViolations2025"}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "texts").mkdir(exist_ok=True)
    viol = pd.read_parquet(ANA / "violations_analysis.parquet")
    insp = pd.read_parquet(ANA / "inspections_analysis.parquet")
    est = pd.read_parquet(ANA / "establishments_analysis.parquet")
    flagged = pd.read_parquet(ANA / "source_rows_flagged.parquet")

    est = est.sort_values("establishment_id").reset_index(drop=True)
    eidx = {e: i for i, e in enumerate(est.establishment_id)}
    cat_idx = {c: i for i, c in enumerate(CAT_ORDER)}
    viol = viol.copy()
    viol["e"] = viol.establishment_id.map(eidx)
    viol["c"] = viol.category.map(cat_idx).fillna(len(CAT_ORDER) - 1).astype(int)
    viol["p"] = viol.pest_class.map({k: i for i, k in enumerate(PEST_ORDER)}).fillna(-1).astype(int)
    viol["d"] = (viol.inspection_date - EPOCH).dt.days.astype(int)
    # Recurrence: same establishment + section cited on an earlier inspection date
    first = viol.groupby(["establishment_id", "section_norm"]).inspection_date.transform("min")
    viol["r"] = (viol.inspection_date > first).astype(int)

    # Points: violations with coordinates
    pv = viol[viol.has_coords].sort_values(["d", "e"])
    points = {"n": int(len(pv)), "fields": ["d", "e", "c", "p", "r", "y"],
              "d": pv.d.tolist(), "e": pv.e.tolist(), "c": pv.c.tolist(), "p": pv.p.tolist(),
              "r": pv.r.tolist(), "y": pv.analysis_year.astype(int).tolist()}
    (OUT / "points.json").write_text(json.dumps(points, separators=(",", ":")))

    # Establishments
    dedup_viol = viol.groupby("establishment_id").size()
    insp_n = insp.groupby("establishment_id").size()
    rec_n = viol[viol.r == 1].groupby("establishment_id").size()
    est_out = []
    has = est.lat.notna()
    ex = np.full(len(est), np.nan); ey = np.full(len(est), np.nan)
    ex[has.values], ey[has.values] = TO_UTM.transform(est.lon[has].values, est.lat[has].values)
    est["x"], est["y"] = ex, ey
    import sys as _sys
    _sys.path.insert(0, str(ROOT / "analysis"))
    from cuisine import main as cuisine_main
    _cz = cuisine_main().set_index("establishment_id")
    for _, r in est.iterrows():
        _c = _cz.loc[r.establishment_id] if r.establishment_id in _cz.index else None
        _first = None if pd.isna(r.first_year) else int(r.first_year)
        est_out.append({"id": r.establishment_id, "name": r["name"] if isinstance(r["name"], str) else "",
                        "address": r.address if isinstance(r.address, str) else "",
                        "city": r.city if isinstance(r.city, str) else "", "zip": r.zip5 if isinstance(r.zip5, str) else "",
                        "lat": None if pd.isna(r.lat) else round(float(r.lat), 6),
                        "lon": None if pd.isna(r.lon) else round(float(r.lon), 6),
                        "first": None if pd.isna(r.first_year) else int(r.first_year),
                        "last": None if pd.isna(r.last_year) else int(r.last_year),
                        "n_names": int(r.n_names) if not pd.isna(r.n_names) else 0,
                        "cuisine": (_c.cuisine if _c is not None and isinstance(_c.cuisine, str) else None),
                        "cuisine_src": (_c.cuisine_source if _c is not None else "unresolved"),
                        "cuisine_conf": (_c.cuisine_confidence if _c is not None else "none"),
                        "age": None if _first is None else 2025 - _first,
                        "left_censored": bool(_first is not None and _first <= 2015),
                        "link": r.link_method if isinstance(r.link_method, str) else "",
                        "viol": int(dedup_viol.get(r.establishment_id, 0)),
                        "rec": int(rec_n.get(r.establishment_id, 0)),
                        "insp": int(insp_n.get(r.establishment_id, 0)),
                        "x": None if pd.isna(r.x) else round(float(r.x), 1),
                        "y": None if pd.isna(r.y) else round(float(r.y), 1)})
    (OUT / "establishments.json").write_text(json.dumps(est_out, separators=(",", ":"), ensure_ascii=False))

    # Full violation table (all establishments) so every panel can share the same coordinated filters
    fv = viol.sort_values(["d", "e"])
    secs = sorted(fv.section_norm.fillna("").unique().tolist())
    sidx = {k: i for i, k in enumerate(secs)}
    full = {"fields": ["d", "e", "c", "p", "r", "y", "s"], "secs": secs, "d": fv.d.tolist(), "e": fv.e.tolist(),
            "c": fv.c.tolist(), "p": fv.p.tolist(), "r": fv.r.tolist(), "y": fv.analysis_year.astype(int).tolist(),
            "s": fv.section_norm.fillna("").map(sidx).astype(int).tolist()}
    (OUT / "violations.json").write_text(json.dumps(full, separators=(",", ":")))

    # Grid specification for the KDE (UTM 18N metres); corners in lon/lat for the map overlay
    hx = est.x.dropna(); hy = est.y.dropna()
    x0, x1 = hx.min() - KDE_PAD_M, hx.max() + KDE_PAD_M
    y0, y1 = hy.min() - KDE_PAD_M, hy.max() + KDE_PAD_M
    nx = int(np.ceil((x1 - x0) / KDE_CELL_M)); ny = int(np.ceil((y1 - y0) / KDE_CELL_M))
    x1 = x0 + nx * KDE_CELL_M; y1 = y0 + ny * KDE_CELL_M
    nw = TO_LL.transform(x0, y1); ne = TO_LL.transform(x1, y1)
    se = TO_LL.transform(x1, y0); sw = TO_LL.transform(x0, y0)
    grid = {"crs": "EPSG:32618", "x0": x0, "y0": y0, "x1": x1, "y1": y1, "cell_m": KDE_CELL_M, "nx": nx, "ny": ny,
            "corners_lonlat_nw_ne_se_sw": [[round(c[0], 6), round(c[1], 6)] for c in (nw, ne, se, sw)]}
    (OUT / "grid.json").write_text(json.dumps(grid, indent=1))

    # Inspections with coordinates (denominator for exposure-normalized view)
    ic = insp.copy()  # all inspections; coordinates are looked up through the establishment table
    ic["d"] = (ic.inspection_date - EPOCH).dt.days.astype(int)
    ic["e"] = ic.establishment_id.map(eidx)
    insp_out = {"fields": ["d", "e", "n", "z", "y"], "d": ic.d.tolist(), "e": ic.e.tolist(),
                "n": ic.n_violations.astype(int).tolist(), "z": ic.zero_marker.astype(int).tolist(),
                "y": ic.analysis_year.astype(int).tolist()}
    (OUT / "inspections.json").write_text(json.dumps(insp_out, separators=(",", ":")))

    # Original text, bucketed by establishment index mod 64, lazily loaded in the browser
    src = viol.copy()
    src["raw_text_out"] = src.raw_text.fillna("").str.slice(0, TEXT_MAX)
    src["truncated"] = src.raw_text.fillna("").str.len() > TEXT_MAX
    buckets = {k: [] for k in range(64)}
    for row in src.sort_values(["e", "d"]).itertuples(index=False):
        buckets[int(row.e) % 64].append([int(row.e), int(row.d), int(row.source_year), int(row.source_oid),
                                        row.section_norm if isinstance(row.section_norm, str) else "",
                                        row.category, row.raw_text_out, int(bool(row.truncated))])
    for k, rows in buckets.items():
        with gzip.open(OUT / "texts" / f"bucket_{k}.json.gz", "wt", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, separators=(",", ":"))

    # Boundary (simplified for the web; source is the ArcGIS county boundary layer)
    gj = json.loads((ROOT / "data" / "reference" / "suffolk_boundary_raw.geojson").read_text())
    geom = shape(gj["features"][0]["geometry"]).simplify(0.0003, preserve_topology=True)
    (OUT / "boundary.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "Suffolk County, NY"}, "geometry": mapping(geom)}]}, separators=(",", ":")))

    # Copy analysis results and validation for the dashboard
    for name in ["overview", "temporal", "recurrence", "concentration", "cooccurrence", "sequential", "chains",
                 "spatial", "property", "reporting", "regression", "outliers", "pest_overlay"]:
        shutil.copy(RES / f"{name}.json", OUT / f"{name}.json")
    shutil.copy(RES / "validation.json", OUT / "validation.json")
    shutil.copy(ANA / "build_summary.json", OUT / "build_summary.json")
    # Plain-language "why it matters" tips for violation sections and codes
    import csv as _csv
    _ref = ROOT / "data" / "reference"
    _sec = {r["section"]: r["why_it_matters"] for r in _csv.DictReader(open(_ref / "suffolk_section_tips.csv", encoding="utf-8"))}
    _sec.setdefault("760-1346.13.b", _sec.get("760-1346.1", ""))
    _codes = {r["code"]: {"description": r["source_description"], "tip": r["why_it_matters"], "category": r["suggested_category"]}
              for r in _csv.DictReader(open(_ref / "violation_code_tips.csv", encoding="utf-8"))}
    (OUT / "tips.json").write_text(json.dumps({"suffolk_sections": _sec, "nassau_codes": _codes,
        "note": "Plain-language explanations of why each violation matters. General food-safety reasoning; the regulatory text in the source is the authority."},
        ensure_ascii=False, indent=1))
    service_urls = {y: f"https://services.arcgis.com/JsDD4qdG5r2a7hR5/ArcGIS/rest/services/{n}/FeatureServer"
                    for y, n in LAYER_NAMES.items()}
    meta = {"grid": grid, "service_urls": service_urls, "inspections_total": int(len(ic)),
            "map_item": "https://www.arcgis.com/home/item.html?id=a3663c06871e422b9ba6f972bb54a332",
            "categories": CAT_ORDER, "pest_classes": PEST_ORDER, "epoch": "2011-01-01",
            "points": points["n"], "establishments": len(est_out),
            "inspections_with_coords": int(insp.has_coords.sum()), "text_buckets": 64,
            "generated_from": "data/analysis (see pipeline/*.py)"}
    (OUT / "meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
