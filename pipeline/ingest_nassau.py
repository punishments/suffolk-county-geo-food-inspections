"""Ingest Nassau County food-service inspections from the NYS Health Data (Socrata) dataset 2hcc-shji.
Pages on the system row id, keeps every field as published, stores gzip NDJSON with a SHA-256 hash,
and reconciles the fetched row count against the server's count for the county."""
import gzip
import hashlib
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://health.data.ny.gov/resource/2hcc-shji.json"
COUNTY = "NASSAU"
PAGE = 50000
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "nassau"


def get(params):
    url = BASE + "?" + urllib.parse.urlencode(params)
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"failed after retries: {url[:120]}")


def server_count():
    rows = get({"$select": "count(*) as n", "$where": f"county='{COUNTY}'"})
    return int(rows[0]["n"])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    expected = server_count()
    raw_path = OUT / "nassau_inspections.ndjson.gz"
    fetched = 0
    ids = set()
    offset = 0
    h = hashlib.sha256()
    with gzip.open(raw_path, "wt", encoding="utf-8") as fh:
        while True:
            page = get({"$where": f"county='{COUNTY}'", "$order": ":id", "$limit": PAGE, "$offset": offset})
            if not page:
                break
            for rec in page:
                line = json.dumps(rec, ensure_ascii=False)
                ids.add(hashlib.sha1(line.encode("utf-8")).hexdigest())  # the API omits :id, so count distinct rows by content
                fh.write(line + "\n")
                h.update((line + "\n").encode("utf-8"))
            fetched += len(page)
            offset += len(page)
            print(f"fetched {fetched:,} / {expected:,}", flush=True)
            if len(page) < PAGE:
                break
    manifest = {
        "source": "NYS Health Data, Food Service Establishment Inspections: Beginning 2005 (ACTIVE)",
        "dataset_id": "2hcc-shji", "endpoint": BASE, "county_filter": COUNTY,
        "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "server_count": expected, "rows_fetched": fetched, "distinct_row_hashes": len(ids),
        "exact_duplicate_rows": fetched - len(ids),
        "reconciles": fetched == expected,
        "raw_file": str(raw_path.relative_to(ROOT)),
        "raw_sha256_uncompressed_lines": h.hexdigest(),
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps(manifest, indent=1))
    return 0 if manifest["reconciles"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
