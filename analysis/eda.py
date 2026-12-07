"""Exploratory analysis. Writes data/analysis/results/*.json used by the report and the dashboard.

Conventions
- Unit of violation counts: deduplicated violation rows (is_violation).
- Analysis year = calendar year of the inspection date. Years 2011-2013 and 2016 (a permit snapshot whose
  dates are 2014-2015) are shown but flagged as incomplete/sparse in the report.
- Zero-violation inspections are observable only in 2014-2022. Rate comparisons across the 2022/2023
  boundary are therefore not valid without caveat.
- Multiple testing: Benjamini-Hochberg FDR over each family of tests.
"""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
ANA = ROOT / "data" / "analysis"
RES = ANA / "results"
RES.mkdir(parents=True, exist_ok=True)
FULL_YEARS = list(range(2017, 2023)) + [2024, 2025]  # 2023 excluded from seasonality (ends Oct 31)
CAT_EXCL = {"Unclassified", "No violation (inspection marker)"}


def bh(p: np.ndarray) -> np.ndarray:
    p = np.asarray(p, float)
    n = len(p)
    order = np.argsort(p)
    ranked = p[order] * n / (np.arange(n) + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.clip(q, 0, 1)
    return out


def save(name: str, obj) -> None:
    (RES / f"{name}.json").write_text(json.dumps(obj, indent=2, default=lambda o: o.item() if hasattr(o, "item") else str(o)))


def load():
    viol = pd.read_parquet(ANA / "violations_analysis.parquet")
    insp = pd.read_parquet(ANA / "inspections_analysis.parquet")
    est = pd.read_parquet(ANA / "establishments_analysis.parquet")
    return viol, insp, est


# ---------- 1. Overview and year structure ----------
def overview(viol, insp):
    y = insp.groupby("analysis_year").agg(inspections=("n_violations", "size"),
                                          zero_violation_inspections=("zero_marker", "sum"),
                                          violations=("n_violations", "sum"),
                                          establishments=("establishment_id", "nunique")).reset_index()
    y["viol_per_inspection"] = (y.violations / y.inspections).round(2)
    y["share_zero_inspections"] = (y.zero_violation_inspections / y.inspections).round(3)
    yr_cat = (viol.assign(cat=viol.category.where(~viol.category.isin(CAT_EXCL), None))
              .dropna(subset=["cat"]).groupby(["analysis_year", "cat"]).size().unstack(fill_value=0))
    share = (yr_cat.div(yr_cat.sum(axis=1), axis=0)).round(4)
    overall = viol[~viol.category.isin(CAT_EXCL)].category.value_counts()
    res = {"by_year": y.to_dict("records"),
           "category_totals": overall.to_dict(),
           "category_share_by_year": {str(k): v for k, v in share.to_dict("index").items()},
           "category_counts_by_year": {str(k): v for k, v in yr_cat.to_dict("index").items()}}
    save("overview", res)
    return res


# ---------- 2. Temporal ----------
def temporal(insp, viol):
    m = insp.assign(ym=insp.inspection_date.dt.to_period("M").astype(str))
    mon = m.groupby("ym").agg(inspections=("n_violations", "size"), violations=("n_violations", "sum")).reset_index()
    mon = mon[(mon.ym >= "2017-01") & (mon.ym <= "2025-12")]
    full = insp[insp.analysis_year.isin(FULL_YEARS)].copy()
    full["month"] = full.inspection_date.dt.month
    seas = full.groupby(["analysis_year", "month"]).n_violations.sum().unstack(fill_value=0)
    seas_share = seas.div(seas.sum(axis=1), axis=0)
    index = (seas_share.mean() * 12).round(3)
    # Inspection-count seasonality (sampling calendar) separate from violation intensity
    insp_seas = full.groupby(["analysis_year", "month"]).size().unstack(fill_value=0)
    insp_index = ((insp_seas.div(insp_seas.sum(axis=1), axis=0)).mean() * 12).round(3)
    mon["rolling3_violations"] = mon.violations.rolling(3, min_periods=1).mean().round(1)
    # Month anomaly: residual vs same-calendar-month mean across full years (z on log counts)
    mon["month_num"] = mon.ym.str[5:].astype(int)
    anomalies = []
    for mnum, g in mon.groupby("month_num"):
        g2 = g[g.ym.str[:4].astype(int).isin(FULL_YEARS)]
        if len(g2) < 3:
            continue
        lg = np.log(g2.violations.clip(lower=1))
        mu, sd = lg.mean(), lg.std(ddof=1)
        for _, r in g2.iterrows():
            z = (np.log(max(r.violations, 1)) - mu) / sd if sd > 0 else 0
            if abs(z) >= 2:
                anomalies.append({"ym": r.ym, "violations": int(r.violations), "z_log": round(float(z), 2)})
    # Annual share of inspections by month for 2023-2025 to show partial coverage
    coverage = insp.groupby("analysis_year").inspection_date.agg(["min", "max"]).astype(str).reset_index()
    res = {"monthly": mon.drop(columns=["month_num"]).to_dict("records"),
           "violation_seasonal_index": {int(k): float(v) for k, v in index.items()},
           "inspection_seasonal_index": {int(k): float(v) for k, v in insp_index.items()},
           "monthly_anomalies_log_z_ge_2": sorted(anomalies, key=lambda d: d["z_log"]),
           "date_coverage_by_analysis_year": coverage.to_dict("records")}
    save("temporal", res)
    return res


# ---------- 3. Recurrence ----------
def recurrence(viol):
    v = viol[viol.analysis_year.notna()].sort_values(["establishment_id", "section_norm", "inspection_date"]).copy()
    first_date = v.groupby(["establishment_id", "section_norm"]).inspection_date.transform("min")
    v["is_recurrence"] = v.inspection_date > first_date
    pairs = v.groupby(["establishment_id", "section_norm"]).inspection_date.nunique()
    per_est_cat = v.groupby(["establishment_id", "category"]).inspection_date.nunique()
    by_cat = v.groupby("category").agg(violations=("row_id", "size"), recurrence_share=("is_recurrence", "mean"))
    by_cat["recurrence_share"] = by_cat.recurrence_share.round(3)
    top_sections = (v.groupby("section_norm").agg(violations=("row_id", "size"),
                                                  establishments=("establishment_id", "nunique"))
                    .sort_values("violations", ascending=False).head(25).reset_index())
    res = {"share_violations_that_recur_same_section": round(float(v.is_recurrence.mean()), 4),
           "est_section_pairs": int(len(pairs)),
           "pairs_in_2plus_inspections": int((pairs >= 2).sum()),
           "share_pairs_in_2plus_inspections": round(float((pairs >= 2).mean()), 4),
           "est_category_pairs_in_2plus": int((per_est_cat >= 2).sum()),
           "by_category": by_cat.reset_index().to_dict("records"),
           "top_sections": top_sections.to_dict("records")}
    save("recurrence", res)
    return res


# ---------- 4. Concentration ----------
def concentration(viol, est):
    per = viol.groupby("establishment_id").size().sort_values(ascending=False)
    n = len(per)
    cs = per.cumsum() / per.sum()

    def gini(x):
        x = np.sort(np.asarray(x, float))
        n_ = len(x)
        return float((2 * np.arange(1, n_ + 1) - n_ - 1).dot(x) / (n_ * x.sum()))

    res = {"establishments_with_violations": int(n),
           "total_violations": int(per.sum()),
           "gini": round(gini(per.values), 3),
           "top1pct_share": round(float(per.head(max(1, int(n * .01))).sum() / per.sum()), 3),
           "top10pct_share": round(float(per.head(int(n * .10)).sum() / per.sum()), 3),
           "top20pct_share": round(float(per.head(int(n * .20)).sum() / per.sum()), 3),
           "median_violations_per_establishment": float(per.median()),
           "max_violations_establishment": int(per.max()),
           "top15": [{"establishment_id": i, "violations": int(c),
                      "name": est.set_index("establishment_id").name.get(i)} for i, c in per.head(15).items()],
           "lorenz_sample": [round(float(cs.iloc[int(q * (n - 1))]), 4) for q in np.linspace(0, 1, 21)]}
    save("concentration", res)
    return res


# ---------- 5. Co-occurrence, correlation, association rules ----------
def cooccurrence(viol, insp):
    v = viol[viol.analysis_year.between(2017, 2025) & ~viol.category.isin(CAT_EXCL)]
    basket = v.groupby(["establishment_id", "inspection_date"]).category.apply(lambda s: sorted(set(s)))
    cats = sorted(v.category.unique())
    M = pd.DataFrame(0, index=range(len(basket)), columns=cats, dtype=np.int8)
    for i, items in enumerate(basket.values):
        for c in items:
            M.iat[i, cats.index(c)] = 1
    N = len(M)
    support = M.mean()
    co = M.T.dot(M) / N
    # Pairwise chi-square + lift + phi
    rows = []
    for i, a in enumerate(cats):
        for b in cats[i + 1:]:
            n11 = int((M[a] & M[b]).sum())
            n1a = int(M[a].sum()); n1b = int(M[b].sum())
            if n11 == 0:
                continue
            ct = np.array([[n11, n1a - n11], [n1b - n11, N - n1a - n1b + n11]])
            chi2, p, _, _ = stats.chi2_contingency(ct, correction=False)
            phi = (n11 * (N - n1a - n1b + n11) - (n1a - n11) * (n1b - n11)) / np.sqrt(
                max(1.0, n1a * n1b * (N - n1a) * (N - n1b)))
            lift = (n11 / N) / (support[a] * support[b])
            rows.append({"a": a, "b": b, "support_pair": round(n11 / N, 4), "support_a": round(support[a], 4),
                         "support_b": round(support[b], 4), "conf_a_to_b": round(n11 / n1a, 4),
                         "conf_b_to_a": round(n11 / n1b, 4), "lift": round(lift, 3), "phi": round(phi, 4),
                         "chi2": round(chi2, 1), "p": float(p)})
    pr = pd.DataFrame(rows)
    pr["q_bh"] = bh(pr.p.values)
    phi_mat = pd.DataFrame(np.eye(len(cats)), index=cats, columns=cats)
    for r in rows:
        phi_mat.loc[r["a"], r["b"]] = phi_mat.loc[r["b"], r["a"]] = r["phi"]
    rules = pr[(pr.support_pair >= 0.005)].sort_values("lift", ascending=False)
    res = {"inspections_with_violations": int(N), "categories": cats,
           "support": support.round(4).to_dict(),
           "cooccurrence_support": co.round(4).to_dict(),
           "phi_matrix": phi_mat.round(3).to_dict(),
           "pairs_tested": int(len(pr)),
           "pairs_significant_bh_0_05": int((pr.q_bh < 0.05).sum()),
           "top_rules_by_lift": rules.head(25).to_dict("records"),
           "top_pairs_by_support": pr.sort_values("support_pair", ascending=False).head(15).to_dict("records")}
    save("cooccurrence", res)
    return res


# ---------- 6. Sequential patterns ----------
def _presence_matrix(sets, cats):
    idx = {c: i for i, c in enumerate(cats)}
    M = np.zeros((len(sets), len(cats)), dtype=bool)
    for r, s in enumerate(sets):
        for c in s:
            M[r, idx[c]] = True
    return M


def sequential(viol, insp):
    ins = insp[insp.analysis_year.between(2017, 2025) & ~insp.zero_marker].sort_values(["establishment_id", "inspection_date"]).copy()
    v = viol[viol.analysis_year.between(2017, 2025) & ~viol.category.isin(CAT_EXCL)]
    cats = sorted(v.category.unique())
    presence = v.groupby(["establishment_id", "inspection_date"]).category.agg(lambda s: sorted(set(s)))
    key = pd.MultiIndex.from_frame(ins[["establishment_id", "inspection_date"]])
    ins["cats"] = [presence.get(k, []) for k in key]
    ins["next_cats"] = ins.groupby("establishment_id").cats.shift(-1)
    ins["next_date"] = ins.groupby("establishment_id").inspection_date.shift(-1)
    pairs = ins[ins.next_cats.notna()].copy()
    pairs["gap_days"] = (pairs.next_date - pairs.inspection_date).dt.days
    pairs = pairs[(pairs.gap_days > 0) & (pairs.gap_days <= 730)].reset_index(drop=True)
    P = _presence_matrix(pairs.cats.tolist(), cats)   # prior inspection categories
    Nx = _presence_matrix(pairs.next_cats.tolist(), cats)  # following inspection categories
    out = []
    for i, a in enumerate(cats):
        A = P[:, i]
        if A.sum() < 30 or (~A).sum() < 30:
            continue
        for j, b in enumerate(cats):
            B = Nx[:, j]
            pb_a = B[A].mean(); pb_na = B[~A].mean()
            if pb_na == 0:
                continue
            ct = np.array([[B[A].sum(), (~B[A]).sum()], [B[~A].sum(), (~B[~A]).sum()]])
            _, p, _, _ = stats.chi2_contingency(ct, correction=False)
            out.append({"prior": a, "next": b, "n_prior": int(A.sum()), "p_next_given_prior": round(float(pb_a), 4),
                        "p_next_given_not_prior": round(float(pb_na), 4),
                        "relative_risk": round(float(pb_a / pb_na), 3), "p": float(p)})
    df = pd.DataFrame(out)
    df["q_bh"] = bh(df.p.values) if len(df) else []
    sig = df[(df.q_bh < 0.05)].sort_values("relative_risk", ascending=False)
    # Minor (administrative/facility) -> core food-safety proxy (no authoritative severity field in source)
    minor_cols = [cats.index(c) for c in ["Administrative compliance", "Facility maintenance"] if c in cats]
    core_cols = [cats.index(c) for c in ["Temperature control", "Cross-contamination", "Rodents", "Cockroaches",
                                         "Flies and other insects", "Employee hygiene"] if c in cats]
    minor = P[:, minor_cols].any(axis=1)
    core_next = Nx[:, core_cols].any(axis=1)
    ct = np.array([[core_next[minor].sum(), (~core_next[minor]).sum()], [core_next[~minor].sum(), (~core_next[~minor]).sum()]])
    _, p_proxy, _, _ = stats.chi2_contingency(ct, correction=False)
    proxy = {"n_inspection_pairs": int(len(pairs)),
             "p_core_next_given_minor_prior": round(float(core_next[minor].mean()), 4),
             "p_core_next_given_no_minor_prior": round(float(core_next[~minor].mean()), 4),
             "relative_risk": round(float(core_next[minor].mean() / core_next[~minor].mean()), 3), "p": float(p_proxy)}
    res = {"pairs_used": int(len(pairs)), "median_gap_days": float(pairs.gap_days.median()),
           "tests": int(len(df)), "significant_bh_0_05": int(len(sig)),
           "top_significant_by_relative_risk": sig.head(20).to_dict("records"),
           "minor_to_core_proxy": proxy}
    save("sequential", res)
    return res


# ---------- 7. Chains ----------
STOP = {"THE", "LA", "EL", "NEW", "SAN", "LAS", "LOS", "LE", "DA", "DE", "EAST", "WEST", "NORTH", "SOUTH", "CAFE", "PIZZA", "BAR", "GRILL", "RESTAURANT", "DELI"}


def brand_table(est):
    """Single definition of brand used by chains() and extra.py (regression): first word(s) of the name,
    shared by >=5 establishments, 4+ characters. Heuristic, not a verified franchise list."""
    e = est.copy()
    e["brand"] = e.name.fillna("").str.split().apply(lambda t: " ".join(t[:2]) if t and t[0] in STOP else (t[0] if t else ""))
    counts = e.groupby("brand").establishment_id.nunique()
    chain_brands = counts[(counts >= 5) & (counts.index.str.len() >= 4)]
    e["chain"] = e.brand.where(e.brand.isin(chain_brands.index), None)
    return e, chain_brands


def chains(insp, est):
    e, chain_brands = brand_table(est)
    ins = insp[insp.analysis_year.between(2017, 2022)].merge(e[["establishment_id", "chain"]], on="establishment_id", how="left")
    ins["is_chain"] = ins.chain.notna()
    a = ins[ins.is_chain]; b = ins[~ins.is_chain]
    u, p = stats.mannwhitneyu(a.n_violations, b.n_violations, alternative="two-sided")
    summary = {"chain_brands": int(len(chain_brands)), "chain_establishments": int(e.chain.notna().sum()),
               "inspections_chain": int(len(a)), "inspections_independent": int(len(b)),
               "mean_viol_chain": round(float(a.n_violations.mean()), 2),
               "mean_viol_independent": round(float(b.n_violations.mean()), 2),
               "mannwhitney_p": float(p)}
    per = ins.groupby("chain").agg(inspections=("n_violations", "size"), violations=("n_violations", "sum"),
                                   mean_per_inspection=("n_violations", "mean"), zero_share=("zero_marker", "mean"),
                                   establishments=("establishment_id", "nunique")).sort_values("establishments", ascending=False)
    per = per.reset_index().round(2)
    save("chains", {"summary": summary, "by_brand": per.to_dict("records")})
    return summary


if __name__ == "__main__":
    viol, insp, est = load()
    overview(viol, insp)
    temporal(insp, viol)
    recurrence(viol)
    concentration(viol, est)
    cooccurrence(viol, insp)
    sequential(viol, insp)
    chains(insp, est)
    print("done: descriptive, temporal, recurrence, concentration, co-occurrence, sequential, chains")
