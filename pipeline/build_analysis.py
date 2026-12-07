"""Analysis-ready tables built from classified violations.

Flags added:
  is_duplicate       exact repeat of another row in the same layer, establishment, inspection date,
                     section and text (keeps the first occurrence; the copy is excluded from counts)
  is_violation       non-marker, non-duplicate row (the unit of analysis for violation counts)
  analysis_year      calendar year of the inspection date (layer year kept separately)
  name_conflict      establishment ID carries more than one normalized name across the timeline
Coordinates: only the 2025 layer carries geometry. Each establishment receives the 2025 point for its
source facility ID when one exists; otherwise it has no coordinate and is excluded from spatial analysis.
Outputs: data/analysis/violations_analysis.parquet, inspections_analysis.parquet,
         establishments_analysis.parquet, build_summary.json
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
STD = ROOT / "data" / "standardized"
ANA = ROOT / "data" / "analysis"


def main() -> int:
    ANA.mkdir(parents=True, exist_ok=True)
    v = pd.read_parquet(STD / "violations.parquet")
    v["analysis_year"] = v.inspection_date.dt.year.astype("Int64")

    key = ["source_year", "establishment_id", "inspection_date", "section_norm", "violation_text_clean"]
    nz = ~v.is_zero_violation_marker
    v["is_duplicate"] = False
    v.loc[nz, "is_duplicate"] = v.loc[nz].duplicated(subset=key, keep="first")
    v["is_violation"] = nz & ~v["is_duplicate"]

    # Establishment name conflicts (same source ID, different normalized names)
    src = v[v.link_method == "source_facility_id"]
    names = src.groupby("establishment_id").name_norm.nunique()
    conflict_ids = set(names[names > 1].index)
    v["name_conflict"] = v.establishment_id.isin(conflict_ids)

    # Coordinates from the 2025 geometry layer, keyed by establishment
    c25 = v[(v.source_year == 2025) & v.lat.notna()].groupby("establishment_id")[["lat", "lon"]].first()
    v["lat_est"] = v.establishment_id.map(c25.lat)
    v["lon_est"] = v.establishment_id.map(c25.lon)
    v["has_coords"] = v.lat_est.notna()

    viol = v[v.is_violation].copy()
    viol.to_parquet(ANA / "violations_analysis.parquet", index=False)
    v.to_parquet(ANA / "source_rows_flagged.parquet", index=False)

    insp = (v[~v.is_duplicate].groupby(["establishment_id", "inspection_date"])
            .agg(analysis_year=("analysis_year", "first"), layer_years=("source_year", lambda s: sorted(set(s))),
                 n_violations=("is_violation", "sum"), has_marker=("is_zero_violation_marker", "max"),
                 name_norm=("name_norm", "first"), address_norm=("address_norm", "first"),
                 city_norm=("city_norm", "first"), zip5=("zip5", "first"),
                 lat=("lat_est", "first"), lon=("lon_est", "first"))
            .reset_index())
    insp["n_violations"] = insp.n_violations.astype(int)
    # Zero-violation inspection = recorded inspection with a marker row and no violation rows.
    # In 2017-2022 almost every inspection also carries a marker row, so the marker alone is not the flag.
    insp["zero_marker"] = insp.has_marker & (insp.n_violations == 0)
    insp["has_coords"] = insp.lat.notna()
    insp.to_parquet(ANA / "inspections_analysis.parquet", index=False)

    est = (v.groupby("establishment_id")
           .agg(name=("name_norm", lambda s: s.value_counts().index[0] if s.notna().any() else None),
                n_names=("name_norm", "nunique"), address=("address_norm", "first"), zip5=("zip5", "first"),
                city=("city_norm", "first"), first_year=("analysis_year", "min"), last_year=("analysis_year", "max"),
                lat=("lat_est", "first"), lon=("lon_est", "first"), link_method=("link_method", lambda s: s.mode().iloc[0]))
           .reset_index())
    est.to_parquet(ANA / "establishments_analysis.parquet", index=False)

    summary = {
        "source_rows": int(len(v)),
        "zero_violation_markers": int(v.is_zero_violation_marker.sum()),
        "duplicate_rows_excluded": int(v.is_duplicate.sum()),
        "duplicate_rows_by_layer": v[v.is_duplicate].groupby("source_year").size().to_dict(),
        "violation_rows_analysis": int(len(viol)),
        "inspections_all": int(len(insp)),
        "inspections_zero_violation": int(insp.zero_marker.sum()),
        "establishments": int(est.establishment_id.nunique()),
        "establishments_unlinked_key": int(est.establishment_id.str.startswith("UNL-").sum()),
        "establishments_permit_key": int(est.establishment_id.str.startswith("PERMIT-").sum()),
        "establishments_with_coords": int(est.lat.notna().sum()),
        "violation_rows_with_coords": int(viol.has_coords.sum()),
        "inspections_with_coords": int(insp.has_coords.sum()),
        "id_name_conflict_ids": len(conflict_ids),
        "name_conflict_rows": int(v.name_conflict.sum()),
    }
    (ANA / "build_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
