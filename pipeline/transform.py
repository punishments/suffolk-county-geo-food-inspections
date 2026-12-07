"""Transform immutable raw snapshots into standardized tables.

Outputs (data/standardized/):
  violations.parquet   one row per source row (violation or zero-violation marker)
  inspections.parquet  one row per (establishment, inspection date)
  establishments.parquet  one row per resolved establishment key
Raw snapshots are read-only inputs; nothing here writes to data/raw/.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from normalize import (clean_text, is_null, is_suffolk_zip, normalize_address,  # noqa: E402
                       normalize_city, normalize_name, normalize_zip, parse_section,
                       section_family)
from schema_map import SPATIAL_YEARS, YEAR_SCHEMAS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
STD = ROOT / "data" / "standardized"
VALID_DATE_MIN = pd.Timestamp("2011-01-01")
VALID_DATE_MAX = pd.Timestamp("2026-12-31")


def load_raw(year: int) -> pd.DataFrame:
    path = next((RAW / str(year)).glob("*.ndjson.gz"))
    recs = []
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            attrs = dict(rec["attributes"])
            geom = rec.get("geometry")
            attrs["__lon"] = geom.get("x") if geom else None
            attrs["__lat"] = geom.get("y") if geom else None
            recs.append(attrs)
    df = pd.DataFrame(recs)
    df.attrs["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    df.attrs["file"] = str(path.relative_to(ROOT))
    return df


def to_date(ms_series: pd.Series) -> pd.Series:
    """ArcGIS epoch-millisecond dates -> local calendar date (America/New_York)."""
    if np.issubdtype(ms_series.dtype, np.number):
        ts = pd.to_datetime(ms_series, unit="ms", utc=True, errors="coerce")
    else:
        ts = pd.to_datetime(ms_series, utc=True, errors="coerce")
    return ts.dt.tz_convert("America/New_York").dt.tz_localize(None).dt.normalize()


def standardize_year(year: int) -> tuple[pd.DataFrame, dict]:
    sc = YEAR_SCHEMAS[year]
    raw = load_raw(year)
    oid_col = next(c for c in raw.columns if c in ("FID", "ObjectId", "OBJECTID", "objectid"))
    out = pd.DataFrame({
        "source_year": year,
        "source_oid": raw[oid_col].astype("int64"),
        "source_layer": Path(raw.attrs["file"]).name.replace(".ndjson.gz", ""),
        "raw_id": raw[sc["id"]].map(clean_text) if sc["id"] in raw else None,
        "raw_name": raw[sc["name"]].map(clean_text),
        "raw_address": raw[sc["address"]].map(clean_text),
        "raw_city": raw[sc["city"]].map(clean_text),
        "raw_zip": raw[sc["zip"]].astype(str).where(raw[sc["zip"]].notna(), None),
        "raw_date": raw[sc["date"]],
        "raw_section": raw[sc["section"]].map(lambda v: None if is_null(v) else str(v)),
        "raw_text": raw[sc["text"]].map(lambda v: None if is_null(v) else str(v)),
        "lon": raw["__lon"].astype(float) if "__lon" in raw else np.nan,
        "lat": raw["__lat"].astype(float) if "__lat" in raw else np.nan,
    })
    out["inspection_date"] = to_date(out["raw_date"])
    out["date_flag"] = np.where(out.inspection_date.isna(), "unparseable",
                       np.where((out.inspection_date < VALID_DATE_MIN) | (out.inspection_date > VALID_DATE_MAX),
                                "out_of_range", "ok"))

    # Identity fields
    if year == 2016:
        out["id_scheme"] = "permit_number"
        out["facility_id_src"] = out.raw_id.map(lambda v: f"PERMIT-{int(float(v))}" if v else None)
    else:
        out["id_scheme"] = "facility_id"
        out["facility_id_src"] = out.raw_id.map(lambda v: v.upper() if v else None)
    out["name_norm"] = out.raw_name.map(normalize_name)
    out["address_norm"] = out.raw_address.map(normalize_address)
    out["city_norm"] = out.raw_city.map(normalize_city)
    zips = out.raw_zip.map(normalize_zip)
    out["zip5"] = zips.map(lambda t: t[0])
    out["zip_flag"] = zips.map(lambda t: t[1])
    out["zip_suffolk"] = out.zip5.map(is_suffolk_zip)

    # Section / code parsing
    parsed = [parse_section(s, t) for s, t in zip(out.raw_section, out.raw_text)]
    out["section_norm"] = [p[0] for p in parsed]
    out["section_parse_status"] = [p[1] for p in parsed]
    out["code_family"] = out.raw_section.map(lambda s: section_family(clean_text(s)) if s else "NULL")

    # Zero-violation markers: source rows with no section and no text
    out["is_zero_violation_marker"] = out.raw_section.isna() & out.raw_text.isna()
    out["violation_text_clean"] = out.raw_text.map(clean_text)
    out["source_row_sha"] = [hashlib.sha1(
        f"{year}|{a}|{b}|{c}|{d}".encode()).hexdigest()[:16]
        for a, b, c, d in zip(out.raw_id, out.inspection_date, out.raw_section, out.raw_text)]  # noqa: E501

    # Extra columns preserved for 2016
    for col in sc.get("extra", []):
        out[f"src_{col.lower()}"] = raw[col].map(lambda v: None if is_null(v) else str(v)) if col in raw else None

    stats = {"year": year, "rows": len(out), "source_file": raw.attrs["file"],
             "source_sha256": raw.attrs["sha256"], "date_flags": out.date_flag.value_counts().to_dict(),
             "zero_violation_markers": int(out.is_zero_violation_marker.sum()),
             "null_section_rows": int(out.raw_section.isna().sum()),
             "null_text_rows": int(out.raw_text.isna().sum()),
             "null_facility_id": int(out.raw_id.isna().sum()),
             "zip_flags": out.zip_flag.value_counts().to_dict(),
             "section_parse": out.section_parse_status.value_counts().to_dict(),
             "code_family": out.code_family.value_counts().to_dict()}
    return out, stats


def resolve_establishments(v: pd.DataFrame) -> pd.DataFrame:
    """Assign establishment_id.
    1. Source facility ID where present (FA-number). Stable across the 2017-2025 layers.
    2. Otherwise (2018 has no IDs; 2016 uses permit numbers) link by normalized name + address
       to an ID seen in any year. Unique match -> linked; no match -> unlinked key.
    """
    v = v.copy()
    v["establishment_id"] = v["facility_id_src"]
    v["link_method"] = np.where(v.facility_id_src.notna() & ~v.facility_id_src.str.startswith("PERMIT", na=False),
                                "source_facility_id", None)
    key = v.name_norm.fillna("") + " | " + v.address_norm.fillna("")
    v["addr_key"] = key
    src = v[v.link_method == "source_facility_id"]
    lookup = src.groupby("addr_key").establishment_id.agg(lambda s: sorted(set(s)))
    need = v.link_method.isna()
    uniq = v.loc[need, "addr_key"].drop_duplicates()
    res = pd.DataFrame({"addr_key": uniq})
    res["n_ids"] = res.addr_key.map(lambda k: len(lookup.get(k, [])) if k in lookup.index else 0)
    res["eid"] = res.addr_key.map(lambda k: lookup[k][0] if (k in lookup.index and len(lookup[k]) == 1) else None)
    res["how"] = np.select([res.n_ids == 1, res.n_ids > 1], ["name_address_match", "ambiguous_name_address"],
                           default="unlinked_no_match")
    res = res.set_index("addr_key")
    hows = v.loc[need, "addr_key"].map(res.how)
    eids = v.loc[need, "addr_key"].map(res.eid)
    v.loc[need, "link_method"] = hows.values
    fallback = np.array(["UNL-" + hashlib.sha1(k.encode()).hexdigest()[:8].upper() for k in v.loc[need, "addr_key"]])
    v.loc[need, "establishment_id"] = np.where(eids.notna(), eids.astype(object), fallback)
    v["establishment_id"] = v["establishment_id"].fillna("UNKNOWN")
    return v


def build_inspections(v: pd.DataFrame) -> pd.DataFrame:
    g = v.groupby(["establishment_id", "inspection_date"], dropna=False)
    insp = g.agg(source_year=("source_year", "min"),
                 n_rows=("source_oid", "size"),
                 n_violation_rows=("is_zero_violation_marker", lambda s: int((~s).sum())),
                 zero_violation_marker=("is_zero_violation_marker", "max"),
                 name_norm=("name_norm", "first"),
                 address_norm=("address_norm", "first"),
                 zip5=("zip5", "first")).reset_index()
    insp["inspection_year"] = insp.inspection_date.dt.year
    return insp


def main() -> int:
    STD.mkdir(parents=True, exist_ok=True)
    frames, stats = [], []
    for y in sorted(YEAR_SCHEMAS):
        df, st = standardize_year(y)
        frames.append(df)
        stats.append(st)
        print(f"[{y}] rows={st['rows']:,} zero_markers={st['zero_violation_markers']:,} dates={st['date_flags']}")
    v = pd.concat(frames, ignore_index=True)
    v = resolve_establishments(v)
    v["row_id"] = v.source_year.astype(str) + "-" + v.source_oid.astype(str)
    v.loc[v.lat.isna(), ["lat", "lon"]] = np.nan
    v.to_parquet(STD / "source_rows.parquet", index=False)
    insp = build_inspections(v)
    insp.to_parquet(STD / "inspections.parquet", index=False)
    (STD / "transform_stats.json").write_text(json.dumps(stats, indent=2, default=str))
    print(f"source rows={len(v):,} inspections={len(insp):,} establishments={v.establishment_id.nunique():,}")
    print(v.link_method.value_counts(dropna=False).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
