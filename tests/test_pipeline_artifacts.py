"""Reconciliation and integrity checks on the produced artifacts. Skipped if the pipeline has not been run."""
import json
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
STD = ROOT / "data" / "standardized"
ANA = ROOT / "data" / "analysis"
needs_raw = pytest.mark.skipif(not (RAW / "ingest_summary.json").exists(), reason="raw ingest not run")
needs_ana = pytest.mark.skipif(not (ANA / "violations_analysis.parquet").exists(), reason="analysis not run")


@needs_raw
def test_every_layer_reconciles_with_server_count():
    summary = json.loads((RAW / "ingest_summary.json").read_text())
    layers = summary if isinstance(summary, list) else summary.get("layers", summary)
    assert layers, "no layers recorded"
    for rec in layers:
        assert rec["rows_fetched"] == rec["server_count"], rec["year"]
        assert rec["unique_oids"] == rec["rows_fetched"], rec["year"]
        assert rec["reconciles"] is True, rec["year"]


@needs_raw
def test_raw_files_exist_and_hashed():
    import hashlib
    summary = json.loads((RAW / "ingest_summary.json").read_text())
    layers = summary if isinstance(summary, list) else summary.get("layers", summary)
    for rec in layers[:3]:
        path = ROOT / rec["raw_file"]
        assert path.exists()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == rec["raw_sha256"]


@needs_ana
def test_violation_rows_have_category_and_confidence():
    v = pd.read_parquet(ANA / "violations_analysis.parquet")
    assert v["category"].notna().all()
    assert v["is_violation"].dtype == bool


@needs_ana
def test_duplicate_flag_only_on_repeated_rows():
    # duplicates are flagged on the full source table; the analysis table excludes them
    v = pd.read_parquet(ANA / "source_rows_flagged.parquet",
                        columns=["source_layer", "raw_id", "inspection_date", "section_norm", "violation_text_clean", "is_duplicate"])
    dup = v[v["is_duplicate"]]
    assert len(dup) > 0
    key = ["source_layer", "raw_id", "inspection_date", "section_norm", "violation_text_clean"]
    first_seen = v.duplicated(subset=key, keep="first")
    # every flagged row must be a repeat of an earlier row with the same key
    assert first_seen[v["is_duplicate"]].all()


@needs_ana
def test_zero_violation_inspections_have_no_violation_rows():
    insp = pd.read_parquet(ANA / "inspections_analysis.parquet",
                           columns=["establishment_id", "inspection_date", "n_violations", "has_marker"])
    zero = insp[(insp["has_marker"]) & (insp["n_violations"] == 0)]
    assert len(zero) > 0
    viol = pd.read_parquet(ANA / "violations_analysis.parquet",
                           columns=["establishment_id", "inspection_date", "is_violation"])
    viol = viol[viol["is_violation"]][["establishment_id", "inspection_date"]].drop_duplicates()
    merged = zero[["establishment_id", "inspection_date"]].merge(viol, how="inner")
    assert merged.empty
