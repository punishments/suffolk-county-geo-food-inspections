"""Standardise the Nassau raw snapshot into the analysis schema.
Inputs: data/raw/nassau/nassau_inspections.ndjson.gz (NYS Health Data 2hcc-shji, county NASSAU).
Outputs: data/standardized/nassau_violations.parquet, data/standardized/nassau_inspections.parquet,
data/standardized/nassau_build.json. Every raw field is kept; derived fields are prefixed with n_ or are documented."""
import csv
import gzip
import hashlib
import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "nassau" / "nassau_inspections.ndjson.gz"
STD = ROOT / "data" / "standardized"
TIPS = ROOT / "data" / "reference" / "violation_code_tips.csv"
GRADE_RE = re.compile(r"(?:Grade|[Rr]ating|[Ss]core\s*Grade)\s*[:=]?\s*([A-E])\b")  # grades are A-E only; case-sensitive letter


def norm_name(s):
    s = (s or "").upper().replace("&", " AND ")
    s = re.sub(r"[^A-Z0-9 ]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_addr(s):
    s = (s or "").upper()
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = re.sub(r"\b(STREET)\b", "ST", s); s = re.sub(r"\b(AVENUE|AVE)\b", "AVE", s); s = re.sub(r"\b(ROAD|RD)\b", "RD", s)
    s = re.sub(r"\b(BOULEVARD|BLVD)\b", "BLVD", s); s = re.sub(r"\b(SUITE|STE|UNIT|APT|#)\s*\w+\b", "", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_comment(c):
    c = c.strip() if isinstance(c, str) else ""
    out = {"n_grade": None, "n_appearance_order": bool(re.search(r"Appearance order", c, re.I)),
           "n_seats": None, "n_fmtc_listed": bool(re.search(r"FMTC", c)), "n_free_text": None}
    m = GRADE_RE.search(c)
    if m:
        out["n_grade"] = next(g for g in m.groups() if g).upper()
    m = re.search(r"Seat(?:s|ing count)?:?\s*(\d+)", c, re.I)
    if m:
        out["n_seats"] = int(m.group(1))
    # Free text: remove the structured pieces and keep what is left as the inspector's note
    rest = re.sub(r"Grade:\s*[A-Z]\s*\|?", "", c)
    rest = re.sub(r"\|?\s*Seats?:?\s*\d+", "", rest)
    rest = re.sub(r"\|?\s*Permit[^|]*", "", rest)
    rest = re.sub(r"\|?\s*FMTC[^|]*", "", rest)
    rest = re.sub(r"Inspection ratings?:.*?[A-Z]\b", "", rest)
    rest = re.sub(r"\s+", " ", rest).strip(" |.-")
    out["n_free_text"] = rest or None
    return out


def main():
    tips = {r["code"]: r for r in csv.DictReader(open(TIPS, encoding="utf-8"))}
    rows = []
    with gzip.open(RAW, "rt", encoding="utf-8") as f:
        for i, line in enumerate(f):
            rec = json.loads(line)
            rec["n_raw_line"] = i
            rec["n_row_hash"] = hashlib.sha1(line.encode("utf-8")).hexdigest()
            rows.append(rec)
    df = pd.DataFrame(rows)
    n_raw = len(df)
    dup_mask = df.duplicated(subset=[c for c in df.columns if not c.startswith("n_")], keep="first")
    n_exact_dup = int(dup_mask.sum())
    df = df[~dup_mask].copy()

    df["inspection_date"] = pd.to_datetime(df["date_of_inspection"], errors="coerce").dt.normalize()
    df["n_facility_code"] = df["facility_code"].fillna("").str.strip()
    df["n_facility_name"] = df["facility"].fillna("").str.strip()
    df["n_name_norm"] = df["n_facility_name"].map(norm_name)
    df["n_address_norm"] = df["facility_address"].fillna(df["address"]).map(norm_addr)
    df["n_municipality"] = df["facility_municipality"].fillna("").str.strip().str.upper()
    df["n_zip5"] = df["facility_postal_zipcode"].fillna("").str.strip().str[:5]
    df["n_lat"] = pd.to_numeric(df["latitude"], errors="coerce")
    df["n_lon"] = pd.to_numeric(df["longitude"], errors="coerce")
    df["n_item"] = df["violation_item"].fillna("").str.strip()
    df["n_is_marker"] = df["n_item"].isin(["None", ""]) | df["violation_description"].isna()
    df["n_critical"] = df["critical_violation"].fillna("").str.contains("^Critical", case=False, regex=True) & ~df["critical_violation"].fillna("").str.contains("Not Critical", case=False)
    df["n_category"] = df["n_item"].map(lambda c: tips[c]["suggested_category"] if c in tips else None)
    parsed = pd.DataFrame([parse_comment(c) for c in df["inspection_comments"]], index=df.index)
    df = pd.concat([df, parsed], axis=1)

    # Inspection-level table: remarks and grade repeat on every violation row, so they are stored once per inspection
    key = ["n_facility_code", "inspection_date"]
    insp = (df.groupby(key, dropna=False)
              .agg(n_violation_rows=("n_is_marker", lambda s: int((~s).sum())),
                   n_critical_rows=("n_critical", "sum"),
                   n_grade=("n_grade", "first"), n_seats=("n_seats", "first"),
                   n_appearance_order=("n_appearance_order", "max"), n_free_text=("n_free_text", "first"),
                   n_name=("n_facility_name", "first"), n_address=("n_address_norm", "first"),
                   n_municipality=("n_municipality", "first"), n_zip5=("n_zip5", "first"),
                   n_lat=("n_lat", "first"), n_lon=("n_lon", "first"))
              .reset_index())
    insp["n_zero_violation_marker"] = insp["n_violation_rows"].eq(0)
    viol = df[~df.n_is_marker].copy()

    STD.mkdir(parents=True, exist_ok=True)
    keep_v = ["n_facility_code", "n_facility_name", "n_name_norm", "n_address_norm", "n_municipality", "n_zip5", "n_lat", "n_lon",
              "inspection_date", "n_item", "violation_description", "critical_violation", "n_critical", "n_category",
              "n_free_text", "n_grade", "n_appearance_order", "n_row_hash"]
    viol[keep_v].to_parquet(STD / "nassau_violations.parquet", index=False)
    insp.to_parquet(STD / "nassau_inspections.parquet", index=False)
    summary = {"raw_rows": n_raw, "exact_duplicate_rows_removed": n_exact_dup, "rows_after_dedup": int(len(df)),
               "violation_rows": int(len(viol)), "marker_rows": int(df.n_is_marker.sum()),
               "inspections": int(len(insp)), "zero_violation_inspections": int(insp.n_zero_violation_marker.sum()),
               "facilities": int(df.n_facility_code.nunique()),
               "date_range": [str(df.inspection_date.min().date()), str(df.inspection_date.max().date())],
               "grade_counts": viol.drop_duplicates(["n_facility_code", "inspection_date"]).n_grade.value_counts(dropna=True).to_dict(),
               "codes_without_tip": sorted(set(viol.n_item) - set(tips)),
               "rows_with_coordinates_share": round(float(df.n_lat.notna().mean()), 4),
               "municipalities": int(df.n_municipality.nunique())}
    (STD / "nassau_build.json").write_text(json.dumps(summary, indent=1, default=str))
    print(json.dumps(summary, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
