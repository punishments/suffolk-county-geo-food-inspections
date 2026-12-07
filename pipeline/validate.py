"""Data quality validation. Produces data/analysis/results/validation.json and reports/validation_report.md.
All figures are computed from the standardized tables; nothing is hand-entered."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
STD = ROOT / "data" / "standardized"
ANA = ROOT / "data" / "analysis"
OUT = ROOT / "data" / "analysis" / "results"
REP = ROOT / "reports"


def main() -> int:
    man = json.loads((RAW / "ingest_summary.json").read_text())
    src = pd.read_parquet(STD / "source_rows.parquet")
    flagged = pd.read_parquet(ANA / "source_rows_flagged.parquet")
    viol = pd.read_parquet(ANA / "violations_analysis.parquet")
    insp = pd.read_parquet(ANA / "inspections_analysis.parquet")
    summ = json.loads((ANA / "build_summary.json").read_text())

    layers = [{"year": m["year"], "layer": m["service"], "server_count": m["server_count"],
               "rows_fetched": m["rows_fetched"], "unique_oids": m["unique_oids"],
               "reconciles": m["reconciles"], "spatial": m["spatial"],
               "raw_sha256": m["raw_sha256"][:16], "fetched_utc": m["fetched_utc"]} for m in man]

    # Missingness on raw canonical fields per layer
    miss = []
    for y, g in src.groupby("source_year"):
        miss.append({"year": int(y), "rows": int(len(g)),
                     "raw_id_missing": int(g.raw_id.isna().sum()),
                     "raw_name_missing": int(g.raw_name.isna().sum()),
                     "raw_address_missing": int(g.raw_address.isna().sum()),
                     "raw_zip_missing": int(g.raw_zip.isna().sum()),
                     "raw_section_missing": int(g.raw_section.isna().sum()),
                     "raw_text_missing": int(g.raw_text.isna().sum()),
                     "section_missing_but_text_present": int((g.raw_section.isna() & g.raw_text.notna()).sum()),
                     "zero_violation_markers": int(g.is_zero_violation_marker.sum()),
                     "invalid_date": int((g.date_flag != "ok").sum())})

    # Schema and identity
    id_scheme = src.groupby("source_year").agg(facility_id_present=("raw_id", lambda s: int(s.notna().sum())),
                                              distinct_source_ids=("raw_id", "nunique")).reset_index()

    # Zip repairs
    zips = src.groupby(["source_year", "zip_flag"]).size().unstack(fill_value=0).reset_index()

    # Section parsing
    sec = src.groupby(["source_year", "section_parse_status"]).size().unstack(fill_value=0).reset_index()

    # Code families
    fam = src.groupby(["source_year", "code_family"]).size().unstack(fill_value=0).reset_index()

    # Duplicates and identity
    dup = flagged.groupby("source_year").agg(rows=("row_id", "size"), duplicate_copies=("is_duplicate", "sum")).reset_index()
    link = flagged.groupby(["source_year", "link_method"]).size().unstack(fill_value=0).reset_index()

    # Classification
    cls_conf = viol.groupby(["category_method", "category_confidence"]).size().reset_index(name="rows")
    pest = viol[viol.pest_class.notna()].groupby("pest_class").size().reset_index(name="rows")

    # Coverage
    cov = {"coords_source_rows_by_year": flagged.groupby("source_year").lat.apply(lambda s: int(s.notna().sum())).to_dict(),
           "violation_rows_with_coords_share": round(float(viol.has_coords.mean()), 4),
           "inspections_with_coords_share": round(float(insp.has_coords.mean()), 4),
           "date_range_by_analysis_year": flagged.groupby("source_year").inspection_date.agg(["min", "max"]).astype(str).reset_index().to_dict("records")}

    checks = {
        "row_reconciliation_all_layers": all(l["reconciles"] for l in layers),
        "total_rows_fetched": int(sum(l["rows_fetched"] for l in layers)),
        "rows_after_transform_equals_fetched": bool(len(src) == sum(l["rows_fetched"] for l in layers)),
        "dates_unparseable_or_out_of_range": int((src.date_flag != "ok").sum()),
        "rows_with_suffolk_zip_flag_false": int((~src.zip_suffolk).sum()),
    }
    result = {"layers": layers, "missingness": miss, "identity_by_year": id_scheme.to_dict("records"),
              "zip_quality": zips.to_dict("records"), "section_parse": sec.to_dict("records"),
              "code_family": fam.to_dict("records"), "duplicates": dup.to_dict("records"),
              "identity_link_methods": link.to_dict("records"), "classification_method_confidence": cls_conf.to_dict("records"),
              "pest_subtypes": pest.to_dict("records"), "coverage": cov, "checks": checks, "build": summ}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "validation.json").write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps(checks, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
