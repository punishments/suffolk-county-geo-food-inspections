# Suffolk County restaurant inspection violations: geospatial analytics

An interactive dashboard and reproducible pipeline for restaurant health-inspection violations
in Suffolk County, NY, 2016–2025, built from the county's ArcGIS REST layers.

## Status

| Area | State |
|---|---|
| Ingestion (10 yearly layers, paginated, count-reconciled) | Done. 403,729 rows; every layer reconciles to the server count. |
| Standardisation and identity resolution | Done. 33,913 inspections; 8,268 establishment keys. |
| Taxonomy (rule-based, 15 categories plus Unclassified) | Done. Pest subtypes distinguished. |
| EDA and advanced statistics | Done. Results in `data/analysis/results/*.json`. |
| Findings and text EDA report | Done. `docs/data/findings.json`, `reports/eda_findings.md`. |
| Dashboard (map, overview, temporal, relationships, explorer, findings, method) | Built. Smoke-tested in Chromium: all tabs render, map and KDE overlay draw. Basemap tiles are not reachable from the build container. |
| Automated tests | 28 passing (`pytest tests`). |
| Validation report, data dictionary, transformation log, methodology doc | Not yet written. The data for them is in `data/analysis/results/validation.json` and `data/analysis/build_summary.json`. |

## Data

- Source: ArcGIS Online item `a3663c06871e422b9ba6f972bb54a332`, FeatureServer layers under
  `https://services.arcgis.com/JsDD4qdG5r2a7hR5/ArcGIS/rest/services`.
- Years found: 2016–2025. No 2026 restaurant layer was found in the directory.
- Only the 2025 layer carries coordinates. Other years are geocoded only through the establishment
  link, so spatial results describe establishments still present in 2025.
- Raw layers are stored unchanged, gzip-compressed with SHA-256 hashes, under `data/raw/`.

## Limitations that apply to every result

- No severity field exists in the source; severity weighting is disabled.
- No inspection outcome, corrective-action, or enforcement fields exist in 2017–2025.
- Zero-violation inspections are recorded only for 2014–2022. Exposure-normalised rates are offered only for 2017–2022.
- Exact duplicate rows (concentrated in the 2016 permit-level layer) are flagged and excluded from analysis.
- Establishment identity uses source facility IDs first, then normalised name and address; some IDs carry conflicting names.
- Chain membership is a name-based heuristic, not a franchise list.

## Running

```bash
pip install -r requirements.txt   # pandas, numpy, pyarrow, scipy, scikit-learn, statsmodels, pyproj, shapely
python3 pipeline/ingest.py
python3 pipeline/transform.py
python3 pipeline/build_analysis.py
python3 analysis/eda.py
python3 analysis/spatial.py
python3 analysis/extra.py
python3 pipeline/validate.py
python3 pipeline/export_dashboard.py
python3 pipeline/findings.py
pytest tests
```

View the dashboard by serving `docs/` over HTTP (the page cannot read local files directly):

```bash
cd docs && python3 -m http.server 8000
```

Then open http://localhost:8000/ .

## Layout

- `pipeline/` ingestion, schema maps, normalisation, transformation, classification, export, findings
- `taxonomy/taxonomy.json` violation rules (section regexes, keywords, pest evidence)
- `analysis/` EDA, spatial statistics, property succession, reporting and regression
- `docs/` static site (the dashboard) (MapLibre GL, vendored; KDE in `js/kde.js`)
- `reports/eda_findings.md` generated research summary
- `tests/` pytest suite

## Viewing the dashboard on GitHub Pages

The dashboard is a static site in `docs/`. To view it from GitHub, enable Pages for this repository with the source set to the `main` branch and the `/docs` folder. The page loads its data from `docs/data/` with relative paths, so it works from a project Pages URL. Basemap tiles come from OpenStreetMap and need internet access.

The raw layers and the large standardised and analysis tables are not in this repository. Regenerate them with the pipeline steps listed above.

## Pest-activity overlay

`analysis/cuisine.py` infers a cuisine label from each establishment name, then applies manual and web-lookup labels from `data/reference/cuisine_lookup.csv` (with a source note and confidence per name). `analysis/pest_overlay.py` computes pest-related violation rates (rodents, cockroaches, flies and insects) by cuisine, by years since first recorded inspection, and by violation volume, for 2017–2022 only. Results: `data/analysis/results/pest_overlay.json`, shown on the Relationships tab.

## Nassau County

`pipeline/ingest_nassau.py` pages through the NYS Health Data food-service inspection dataset (2hcc-shji, county NASSAU) through its Socrata API, keeping every field. `pipeline/build_nassau.py` removes exact duplicate rows, maps each violation code to a category, and extracts grades and other details from the inspection comments. The "why it matters" tips for every code are in `data/reference/violation_code_tips.csv` (Nassau codes) and `data/reference/suffolk_section_tips.csv` (Suffolk sections).
