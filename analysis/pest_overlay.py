"""Pest-related violations (rodents, cockroaches, flies/insects) by establishment cuisine, age and violation count.
Outputs data/analysis/results/pest_overlay.json. Cuisine is inferred (see analysis/cuisine.py); age is
years since the first recorded inspection year, measured to 2025. Establishments whose first record is in the
earliest data year are flagged left-censored: their true age is unknown and at least this large."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cuisine import main as cuisine_main  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ANA = ROOT / "data" / "analysis"
PEST = ["Rodents", "Cockroaches", "Flies and other insects"]
END_YEAR = 2025
WINDOW = (2017, 2022)  # years used for all rates
CENSOR_YEAR = 2015  # first recorded in 2015 or earlier -> age is a lower bound


def bh(p):
    p = np.asarray(p, float); n = len(p); o = np.argsort(p); r = np.empty(n); ranked = p[o] * n / np.arange(1, n + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]; out = np.empty(n); out[o] = np.minimum(q, 1); return out


def build():
    est = cuisine_main()[["establishment_id", "name", "first_year", "last_year", "cuisine", "cuisine_source", "cuisine_confidence"]]
    insp = pd.read_parquet(ANA / "inspections_analysis.parquet", columns=["establishment_id", "analysis_year"])
    viol = pd.read_parquet(ANA / "violations_analysis.parquet", columns=["establishment_id", "category", "is_violation", "analysis_year"])
    viol = viol[viol.is_violation]
    # Rates use 2017–2022 only: zero-violation inspections are recorded only through 2022, so later
    # inspections would inflate per-inspection rates for establishments first seen in 2023 or later.
    insp = insp[insp.analysis_year.between(WINDOW[0], WINDOW[1])]
    viol = viol[viol.analysis_year.between(WINDOW[0], WINDOW[1])]
    n_insp = insp.groupby("establishment_id").size().rename("n_inspections")
    n_viol = viol.groupby("establishment_id").size().rename("n_violations")
    n_pest = viol[viol.category.isin(PEST)].groupby("establishment_id").size().rename("n_pest")
    df = est.set_index("establishment_id").join([n_insp, n_viol, n_pest]).fillna({"n_violations": 0, "n_pest": 0})
    df = df[df.n_inspections > 0].copy()
    data_start = int(insp.analysis_year.min())
    df["age_years"] = END_YEAR - df.first_year
    # 2014–2015 first appearances (4,328 establishments) come from the 2016 permit snapshot, which cannot
    # show when a business opened, so their age is unknown beyond "at least this old".
    df["left_censored"] = df.first_year <= CENSOR_YEAR
    df["pest_per_inspection"] = df.n_pest / df.n_inspections
    df["any_pest"] = df.n_pest > 0
    df["pest_share"] = np.where(df.n_violations > 0, df.n_pest / df.n_violations.replace(0, np.nan), np.nan)
    df["viol_per_inspection"] = df.n_violations / df.n_inspections
    return df, data_start


def summarise(g, col):
    return {"n": int(len(g)), "pest_per_inspection": round(float(g.pest_per_inspection.mean()), 3),
            "share_with_any_pest": round(float(g.any_pest.mean()), 3),
            "pest_share_of_violations": round(float(np.nanmean(g.pest_share)), 3) if g.pest_share.notna().any() else None}


def main():
    df, data_start = build()
    res = {"data_start_year": data_start, "censor_year": CENSOR_YEAR, "rate_window": list(WINDOW), "end_year": END_YEAR, "establishments_analysed": int(len(df)),
           "pest_categories": PEST, "tests": {}}
    rest = df[~df.cuisine.fillna("").str.startswith("Institutional") & df.cuisine.notna()]
    res["cuisine_unresolved_establishments"] = int(df.cuisine.isna().sum())
    res["institutional_excluded"] = int(df.cuisine.fillna("").str.startswith("Institutional").sum())

    # 1. cuisine
    by_c = []
    for c, g in rest.groupby("cuisine"):
        if len(g) >= 20:
            by_c.append({"cuisine": c, **summarise(g, "cuisine")})
    by_c.sort(key=lambda d: -d["pest_per_inspection"])
    groups = [g.pest_per_inspection.values for _, g in rest.groupby("cuisine") if len(g) >= 20]
    kw = stats.kruskal(*groups)
    chi_tab = pd.crosstab(rest[rest.cuisine.isin([d["cuisine"] for d in by_c])].cuisine,
                          rest[rest.cuisine.isin([d["cuisine"] for d in by_c])].any_pest)
    chi = stats.chi2_contingency(chi_tab)
    res["by_cuisine"] = by_c
    res["tests"]["cuisine_kruskal_pest_per_inspection"] = {"H": float(kw.statistic), "p": float(kw.pvalue)}
    res["tests"]["cuisine_chi2_any_pest"] = {"chi2": float(chi[0]), "dof": int(chi[2]), "p": float(chi[1])}

    # 2. age (exclude left-censored from the main test; report them separately)
    uncens = df[~df.left_censored]
    bands = pd.cut(uncens.age_years, [-1, 2, 5, 100], labels=["0–2 yrs", "3–5 yrs", "6–9 yrs"])
    by_a = [{"age_band": str(b), **summarise(g, "age")} for b, g in uncens.groupby(bands, observed=True)]
    rho_age = stats.spearmanr(uncens.age_years, uncens.pest_per_inspection)
    cens = df[df.left_censored]
    res["by_age"] = by_a
    res["age_left_censored"] = {"n": int(len(cens)), **summarise(cens, "age")}
    res["tests"]["age_spearman_pest_per_inspection"] = {"rho": float(rho_age.statistic), "p": float(rho_age.pvalue), "n": int(len(uncens))}
    ages = [g.pest_per_inspection.values for _, g in uncens.groupby(bands, observed=True) if len(g) >= 20]
    res["tests"]["age_kruskal_pest_per_inspection"] = {"H": float(stats.kruskal(*ages).statistic), "p": float(stats.kruskal(*ages).pvalue)}

    # 3. violation volume (violations per inspection quartiles)
    q = pd.qcut(df.viol_per_inspection.rank(method="first"), 4, labels=["Q1 (fewest)", "Q2", "Q3", "Q4 (most)"])
    by_v = [{"violation_quartile": str(k), "viol_per_inspection_range": [round(float(g.viol_per_inspection.min()), 2), round(float(g.viol_per_inspection.max()), 2)],
             **summarise(g, "viol")} for k, g in df.groupby(q, observed=True)]
    rho_v = stats.spearmanr(df.viol_per_inspection, df.pest_per_inspection)
    res["by_violation_quartile"] = by_v
    res["tests"]["violations_spearman_pest_per_inspection"] = {"rho": float(rho_v.statistic), "p": float(rho_v.pvalue), "n": int(len(df))}

    # Multiple-testing correction across the family of tests reported here
    fam = [("cuisine_kruskal", res["tests"]["cuisine_kruskal_pest_per_inspection"]["p"]),
           ("cuisine_chi2", res["tests"]["cuisine_chi2_any_pest"]["p"]),
           ("age_spearman", res["tests"]["age_spearman_pest_per_inspection"]["p"]),
           ("age_kruskal", res["tests"]["age_kruskal_pest_per_inspection"]["p"]),
           ("violations_spearman", res["tests"]["violations_spearman_pest_per_inspection"]["p"])]
    q_vals = bh([p for _, p in fam])
    for (name, p), qv in zip(fam, q_vals):
        res["tests"][name + "_bh_q"] = float(qv)

    res["caveats"] = [
        "Cuisine is inferred from establishment names; many names are ambiguous. See cuisine_source and cuisine_confidence.",
        "Age is years since the first recorded inspection year to 2025. Establishments first recorded in 2015 or earlier (mostly 2014–2015, from the 2016 permit snapshot) are excluded from the age tests and reported separately.",
        "Rates use inspections and violations from 2017–2022 only, because zero-violation inspections are recorded only through 2022.",
        "Closed establishments are aged to 2025 even though their records end earlier, so their age is overstated.",
        "Pest counts rise with total violations, so the violation-volume comparison is mainly descriptive; pest share of violations is shown alongside.",
        "Associations are descriptive. Inspector effort, inspection frequency and establishment size are not controlled.",
    ]
    out = RES = ANA / "results" / "pest_overlay.json"
    out.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: v for k, v in res.items() if k in ("tests", "establishments_analysed", "data_start_year")}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
