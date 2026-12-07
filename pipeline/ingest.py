"""
Ingest raw restaurant violation layers from the Suffolk County ArcGIS REST directory.

Principles
- Raw snapshots are written once, gzip-compressed NDJSON, and never modified.
- Every snapshot gets a manifest entry: source URL, server-reported count, fetched count,
  unique object-ID count, SHA-256 of the raw file, schema, and fetch timestamp.
- Pagination uses resultOffset with a stable orderBy on the layer's OID field.
- Reconciliation: fetched rows must equal the server count and unique OIDs must equal rows.

Usage: python pipeline/ingest.py [--years 2016 2017 ...] [--force]
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import gzip
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
SERVICES = "https://services.arcgis.com/JsDD4qdG5r2a7hR5/ArcGIS/rest/services"

# Layer names discovered from the services directory (see docs/discovery.md).
LAYERS = {
    2016: "Restaurant_Violation_Details_2016",
    2017: "RestaurantViolation2017",
    2018: "RestaurantViolations2018",
    2019: "RestaurantViolation2019",
    2020: "RestaurantViolations2020",
    2021: "Restaurant_Violations_2021",
    2022: "Restaurant_Violations_2022",
    2023: "Restaurant_Violations_2023",
    2024: "RestaurantViolations2024",
    2025: "RestaurantViolations2025",
}
SPATIAL_YEARS = {2016, 2025}
UA = "suffolk-food-safety-research/1.0"


def http_json(url: str, params: dict, retries: int = 4) -> dict:
    full = url + "?" + urlencode({**params, "f": "json"})
    last = None
    for attempt in range(retries):
        try:
            req = Request(full, headers={"User-Agent": UA})
            with urlopen(req, timeout=120) as r:
                body = json.loads(r.read().decode("utf-8"))
            if "error" in body:
                raise RuntimeError(f"ArcGIS error: {body['error']}")
            return body
        except Exception as exc:  # noqa: BLE001 - retry any transport/API failure
            last = exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f"failed after {retries} attempts: {full}: {last}")


def layer_meta(service: str) -> dict:
    return http_json(f"{SERVICES}/{service}/FeatureServer/0", {})


def fetch_page(service: str, offset: int, page: int, spatial: bool, oid: str) -> list[dict]:
    params = {
        "where": "1=1",
        "outFields": "*",
        "returnGeometry": "true" if spatial else "false",
        "orderByFields": oid,
        "resultOffset": offset,
        "resultRecordCount": page,
    }
    if spatial:
        params["outSR"] = 4326
    body = http_json(f"{SERVICES}/{service}/FeatureServer/0/query", params)
    return body.get("features", [])


def ingest_year(year: int, force: bool = False) -> dict:
    service = LAYERS[year]
    out_dir = RAW / str(year)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = out_dir / f"{service}.ndjson.gz"
    manifest_path = out_dir / "manifest.json"
    if raw_path.exists() and manifest_path.exists() and not force:
        print(f"[{year}] raw snapshot exists; skipping (use --force to re-download)")
        return json.loads(manifest_path.read_text())

    meta = layer_meta(service)
    oid = next(f["name"] for f in meta["fields"] if f["type"] == "esriFieldTypeOID")
    page = min(int(meta.get("maxRecordCount", 1000)), 1000)
    spatial = year in SPATIAL_YEARS
    count = http_json(f"{SERVICES}/{service}/FeatureServer/0/query",
                      {"where": "1=1", "returnCountOnly": "true"})["count"]
    print(f"[{year}] {service}: server count={count:,} page={page} oid={oid} spatial={spatial}")

    offsets = list(range(0, count, page))
    pages: dict[int, list[dict]] = {}
    with cf.ThreadPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(fetch_page, service, o, page, spatial, oid): o for o in offsets}
        for fut in cf.as_completed(futs):
            pages[futs[fut]] = fut.result()

    feats = [f for o in offsets for f in pages[o]]
    oids = [f["attributes"][oid] for f in feats]
    n_unique = len(set(oids))

    tmp = raw_path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        for f in feats:
            fh.write(json.dumps(f, separators=(",", ":"), ensure_ascii=False) + "\n")
    tmp.replace(raw_path)
    sha = hashlib.sha256(raw_path.read_bytes()).hexdigest()

    manifest = {
        "year": year,
        "service": service,
        "source_url": f"{SERVICES}/{service}/FeatureServer/0",
        "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "server_count": count,
        "rows_fetched": len(feats),
        "unique_oids": n_unique,
        "oid_field": oid,
        "spatial": spatial,
        "page_size": page,
        "raw_file": str(raw_path.relative_to(ROOT)),
        "raw_sha256": sha,
        "reconciles": (len(feats) == count) and (n_unique == len(feats)),
        "schema": [(f["name"], f["type"]) for f in meta["fields"]],
        "server_last_edit_ms": meta.get("editingInfo", {}).get("lastEditDate"),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2))
    status = "OK" if manifest["reconciles"] else "MISMATCH"
    print(f"[{year}] rows={len(feats):,} unique_oids={n_unique:,} server={count:,} -> {status}")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*", type=int, default=sorted(LAYERS))
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    results = [ingest_year(y, args.force) for y in args.years]
    summary = RAW / "ingest_summary.json"
    summary.write_text(json.dumps(results, indent=2))
    bad = [r["year"] for r in results if not r["reconciles"]]
    print(f"total rows={sum(r['rows_fetched'] for r in results):,}; mismatches={bad or 'none'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
