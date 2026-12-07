"""Spatial statistics on projected coordinates (UTM zone 18N, EPSG:32618, metres).

Coverage caveat: coordinates exist only for establishments with a 2025 geometry record. Any spatial result
for earlier years describes establishments still present in 2025 (survivorship), not all restaurants.

Methods
- Global Moran's I on establishment violation counts, k=8 nearest-neighbour weights, 999 permutations.
- Getis-Ord Gi* on a 250 m grid with a 500 m circular neighbourhood (self included); analytic z,
  two-sided normal p, Benjamini-Hochberg FDR across cells.
- HDBSCAN on establishment locations (weights = violation counts) for visual cluster description.
- Persistence: Gi* hot cells (FDR<0.05, z>0) recomputed for each analysis year with coordinates.
"""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy import ndimage, stats
from scipy.spatial import cKDTree
from sklearn.cluster import HDBSCAN

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
ANA = ROOT / "data" / "analysis"
RES = ANA / "results"
RES.mkdir(parents=True, exist_ok=True)
TO_UTM = Transformer.from_crs("EPSG:4326", "EPSG:32618", always_xy=True)
CELL = 250.0
RADIUS = 500.0


def bh(p):
    p = np.asarray(p, float); n = len(p); o = np.argsort(p)
    q = np.minimum.accumulate((p[o] * n / (np.arange(n) + 1))[::-1])[::-1]
    out = np.empty(n); out[o] = np.clip(q, 0, 1); return out


def morans_i(x, xy, k=8, perms=999, seed=1):
    tree = cKDTree(xy)
    _, idx = tree.query(xy, k=k + 1)
    idx = idx[:, 1:]
    n = len(x)
    z = x - x.mean()
    denom = (z ** 2).sum()
    def stat(vals):
        zz = vals - vals.mean()
        return (n / (n * k)) * (zz[:, None] * zz[idx]).sum() / (zz ** 2).sum()
    I = stat(x)
    rng = np.random.default_rng(seed)
    null = np.array([stat(rng.permutation(x)) for _ in range(perms)])
    p = (np.sum(np.abs(null - null.mean()) >= abs(I - null.mean())) + 1) / (perms + 1)
    return {"I": round(float(I), 4), "expected_I": round(float(-1 / (n - 1)), 5),
            "z_perm": round(float((I - null.mean()) / null.std()), 2), "p_perm": round(float(p), 4),
            "n": int(n), "k": k, "perms": perms}


def gi_star(xy, values, cell=CELL, radius=RADIUS):
    """Getis-Ord Gi* on a regular grid; values per point are aggregated to cells."""
    x0, y0 = xy.min(axis=0) - radius
    x1, y1 = xy.max(axis=0) + radius
    nx = int(np.ceil((x1 - x0) / cell)); ny = int(np.ceil((y1 - y0) / cell))
    ix = np.clip(((xy[:, 0] - x0) / cell).astype(int), 0, nx - 1)
    iy = np.clip(((xy[:, 1] - y0) / cell).astype(int), 0, ny - 1)
    grid = np.zeros((ny, nx))
    np.add.at(grid, (iy, ix), values)
    r = int(np.ceil(radius / cell))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    kern = ((xx ** 2 + yy ** 2) * cell ** 2 <= radius ** 2).astype(float)
    wsum = ndimage.convolve(grid, kern * 0 + kern, mode="constant")  # neighbourhood sums of x (weights 1)
    occ = (grid > 0).astype(float)
    n = nx * ny
    xbar = grid.sum() / n
    s = np.sqrt((grid ** 2).sum() / n - xbar ** 2)
    kw = kern.sum()
    wx = ndimage.convolve(grid, kern, mode="constant")
    num = wx - xbar * kw
    den = s * np.sqrt((n * kw - kw ** 2) / (n - 1))
    z = num / den
    p = 2 * (1 - stats.norm.cdf(np.abs(z)))
    # Restrict testing to cells within the study footprint that have any mass in the neighbourhood
    active = ndimage.convolve(occ, kern, mode="constant") > 0
    flat_p = p[active]
    q = np.ones_like(p); q[active] = bh(flat_p)
    return {"z": z, "p": p, "q": q, "active": active, "origin": (x0, y0), "cell": cell,
            "shape": (ny, nx), "grid_counts": grid, "wsum": wsum}


def hot_cells(res, alpha=0.05):
    hot = (res["q"] < alpha) & (res["z"] > 0) & res["active"]
    cold = (res["q"] < alpha) & (res["z"] < 0) & res["active"]
    return hot, cold


def main() -> int:
    est = pd.read_parquet(ANA / "establishments_analysis.parquet")
    viol = pd.read_parquet(ANA / "violations_analysis.parquet")
    e = est.dropna(subset=["lat", "lon"]).copy()
    e[["x", "y"]] = np.column_stack(TO_UTM.transform(e.lon.values, e.lat.values))
    xy_all = e[["x", "y"]].values
    v25 = viol[(viol.analysis_year == 2025) & viol.has_coords]
    per25 = v25.groupby("establishment_id").size()
    e["v2025"] = e.establishment_id.map(per25).fillna(0)
    e25 = e[e.v2025 > 0]  # establishments with at least one 2025 violation
    out = {"coverage": {"establishments_with_coords": int(len(e)),
                        "establishments_with_2025_violation": int(len(e25)),
                        "violations_2025_with_coords": int(e.v2025.sum())}}

    # Global Moran's I on 2025 establishments with violations (all coordinates included as zeros for context)
    out["global_morans_i_2025"] = morans_i(e25.v2025.values.astype(float), e25[["x", "y"]].values)
    out["global_morans_i_2025"]["note"] = "Computed among establishments with >=1 2025 violation (conditional on presence)."

    # Gi* hotspots, 2025 counts
    g25 = gi_star(e25[["x", "y"]].values, e25.v2025.values.astype(float))
    hot, cold = hot_cells(g25)
    out["gi_star_2025"] = {"cells_active": int(g25["active"].sum()), "hot_cells_fdr05": int(hot.sum()),
                           "cold_cells_fdr05": int(cold.sum()),
                           "hot_cell_share_of_active": round(float(hot.sum() / g25["active"].sum()), 4),
                           "max_z": round(float(np.nanmax(g25["z"][g25["active"]])), 2),
                           "cell_m": CELL, "radius_m": RADIUS}

    # Exposure-normalized local test: Poisson neighbourhood test (500 m radius, 250 m cells) comparing observed
    # violations with the expectation implied by the number of establishments in the neighbourhood.
    x0, y0 = e25[["x", "y"]].min().values - RADIUS
    x1, y1 = e25[["x", "y"]].max().values + RADIUS
    nx = int(np.ceil((x1 - x0) / CELL)); ny = int(np.ceil((y1 - y0) / CELL))
    ix = np.clip(((e25.x.values - x0) / CELL).astype(int), 0, nx - 1)
    iy = np.clip(((e25.y.values - y0) / CELL).astype(int), 0, ny - 1)
    G_v = np.zeros((ny, nx)); G_n = np.zeros((ny, nx))
    np.add.at(G_v, (iy, ix), e25.v2025.values); np.add.at(G_n, (iy, ix), 1.0)
    r = int(np.ceil(RADIUS / CELL)); yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    kern = ((xx ** 2 + yy ** 2) * CELL ** 2 <= RADIUS ** 2).astype(float)
    Ov = ndimage.convolve(G_v, kern, mode="constant"); On = ndimage.convolve(G_n, kern, mode="constant")
    active_n = On > 0
    rate0 = G_v.sum() / G_n.sum()
    E = On * rate0
    pois_p = stats.poisson.sf(Ov - 1, E)  # P(X >= O)
    zcell = (Ov - E) / np.sqrt(np.maximum(E, 1e-9))
    pa = pois_p[active_n]
    qa = bh(pa)
    sig_hot = np.zeros_like(active_n); sig_hot[active_n] = (qa < 0.05) & (zcell[active_n] > 0)
    count_hot = (g25["q"] < 0.05) & (g25["z"] > 0) & g25["active"]
    out["exposure_normalized_hotspots_2025"] = {
        "method": "Poisson neighbourhood test: observed violations vs expectation = establishments x citywide rate; 500 m radius; BH-FDR",
        "citywide_violations_per_establishment": round(float(rate0), 2),
        "active_cells": int(active_n.sum()),
        "hot_cells_fdr05": int(sig_hot.sum()),
        "hot_cell_share_of_active": round(float(sig_hot.sum() / active_n.sum()), 4),
        "count_hot_cells_fdr05": int(count_hot.sum()),
        "count_hot_cells_also_exposure_hot": int((count_hot & sig_hot).sum()),
        "count_hot_cells_not_exposure_hot": int((count_hot & ~sig_hot).sum()),
        "count_hot_share_explained_by_establishment_density": round(float(1 - (count_hot & sig_hot).sum() / max(1, count_hot.sum())), 4),
        "max_cell_violations_per_establishment": None,
    }

    # Persistence and migration across years: Gi* on each year's violation counts (coords = 2025 location)
    years = {}
    yr = viol[viol.has_coords & viol.analysis_year.between(2017, 2025)]
    hot_sets = {}
    for y, g in yr.groupby("analysis_year"):
        per = g.groupby("establishment_id").size()
        ee = e[e.establishment_id.isin(per.index)].copy()
        if len(ee) < 50:
            continue
        ee["v"] = ee.establishment_id.map(per).astype(float)
        gy = gi_star(ee[["x", "y"]].values, ee.v.values)
        h, c = hot_cells(gy)
        ox, oy = gy["origin"]; cell = gy["cell"]
        ys, xs = np.nonzero(h)
        centers = set(zip(np.round(ox + (xs + .5) * cell, -2), np.round(oy + (ys + .5) * cell, -2)))
        hot_sets[y] = centers
        years[int(y)] = {"establishments": int(len(ee)), "violations": int(ee.v.sum()),
                         "hot_cells": int(h.sum()), "cold_cells": int(c.sum())}
    if hot_sets:
        all_years = sorted(hot_sets)
        counts = {}
        for y in all_years:
            for cell_c in hot_sets[y]:
                counts[cell_c] = counts.get(cell_c, 0) + 1
        persistent = [c for c, n in counts.items() if n >= max(3, len(all_years) - 2)]
        emerging = [c for c in hot_sets.get(all_years[-1], set()) if c not in hot_sets.get(all_years[0], set())]
        out["persistence"] = {"by_year": years,
                              "cells_hot_in_at_least_(n-2)_years": len(persistent),
                              "cells_hot_in_2025_not_in_first_year": len(emerging),
                              "years_used": all_years,
                              "caveat": "Survivorship: only establishments present in 2025 have coordinates."}

    # Density-based clustering on establishment locations.
    # (a) DBSCAN weighted by 2025 violation counts: eps 300 m, core weight >= 100 violations.
    # (b) HDBSCAN (unweighted) on establishments with >=10 violations in 2025, as a cross-check.
    from sklearn.cluster import DBSCAN
    db = DBSCAN(eps=300.0, min_samples=100).fit(e25[["x", "y"]].values, sample_weight=e25.v2025.values)
    hd = HDBSCAN(min_cluster_size=20, min_samples=10).fit(e25.loc[e25.v2025 >= 10, ["x", "y"]].values)
    def summarize(frame, labels):
        frame = frame.assign(label=labels)
        rows = []
        for lab, g in frame[frame.label >= 0].groupby("label"):
            rows.append({"label": int(lab), "establishments": int(len(g)), "violations_2025": int(g.v2025.sum()),
                         "centroid_lat": round(float(g.lat.mean()), 4), "centroid_lon": round(float(g.lon.mean()), 4),
                         "top_zip": g.zip5.mode().iloc[0] if g.zip5.notna().any() else None,
                         "top_city": g.city.mode().iloc[0] if g.city.notna().any() else None})
        return sorted(rows, key=lambda d: -d["violations_2025"]), int((labels < 0).sum())
    dbc, dbn = summarize(e25, db.labels_)
    hdc, hdn = summarize(e25[e25.v2025 >= 10], hd.labels_)
    out["dbscan_weighted_2025"] = {"clusters": dbc, "noise_establishments": dbn, "eps_m": 300.0, "min_weight": 100}
    out["hdbscan_2025_ge10_violations"] = {"clusters": hdc, "noise_establishments": hdn, "min_cluster_size": 20,
                                           "min_samples": 10, "n_establishments": int((e25.v2025 >= 10).sum())}

    # ZIP-level violation rate with Empirical Bayes shrinkage (2017-2022 with zero-violation inspections recorded)
    insp = pd.read_parquet(ANA / "inspections_analysis.parquet")
    z = insp[insp.analysis_year.between(2017, 2022)].groupby("zip5").agg(inspections=("n_violations", "size"),
                                                                       violations=("n_violations", "sum"))
    z = z[z.index.notna() & (z.inspections >= 20)]
    p0 = z.violations.sum() / z.inspections.sum()
    rate = z.violations / z.inspections
    # Gamma-Poisson EB: prior mean p0, dispersion estimated from method of moments
    var_obs = ((rate - p0) ** 2 * z.inspections).sum() / z.inspections.sum()
    tau2 = max(1e-6, var_obs - p0 / z.inspections.mean())
    shrink = tau2 / (tau2 + p0 / z.inspections)
    z["rate"] = rate.round(3)
    z["eb_rate"] = (p0 + shrink * (rate - p0)).round(3)
    out["zip_rates_2017_2022"] = {"pooled_rate": round(float(p0), 3), "n_zips": int(len(z)),
                                  "top_eb": z.sort_values("eb_rate", ascending=False).head(10).reset_index().to_dict("records"),
                                  "bottom_eb": z.sort_values("eb_rate").head(5).reset_index().to_dict("records")}

    (RES / "spatial.json").write_text(json.dumps(out, indent=2, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    print(json.dumps({k: v for k, v in out.items() if k != "persistence"}, indent=2, default=str)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
