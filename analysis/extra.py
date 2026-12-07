"""Property-level succession, reporting bias, regression, and outlier analyses."""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
ANA = ROOT / "data" / "analysis"
RES = ANA / "results"
CAT_EXCL = {"Unclassified", "No violation (inspection marker)"}


def save(name, obj):
    (RES / f"{name}.json").write_text(json.dumps(obj, indent=2, default=lambda o: o.item() if hasattr(o, "item") else str(o)))


def main():
    viol = pd.read_parquet(ANA / "violations_analysis.parquet")
    insp = pd.read_parquet(ANA / "inspections_analysis.parquet")
    est = pd.read_parquet(ANA / "establishments_analysis.parquet")
    # --- Property-level succession ---
    e = est.dropna(subset=["address"]).copy()
    e = e[e.first_year.notna()]
    addr_groups = e.groupby("address").filter(lambda g: len(g) >= 2)
    pairs = []
    for addr, g in addr_groups.groupby("address"):
        g = g.sort_values(["first_year", "last_year"])
        rows = g.to_dict("records")
        for a in range(len(rows)):
            for b in range(a + 1, len(rows)):
                A, B = rows[a], rows[b]
                if A["establishment_id"] == B["establishment_id"]:
                    continue
                if A["last_year"] < B["first_year"]:  # sequential occupancy, no overlap
                    pairs.append({"address": addr, "pred": A["establishment_id"], "succ": B["establishment_id"],
                                  "pred_name": A["name"], "succ_name": B["name"],
                                  "gap_years": int(B["first_year"] - A["last_year"])})
    sp = pd.DataFrame(pairs)
    addr_multi = e.groupby("address").establishment_id.nunique()
    ins_y = insp[insp.analysis_year.between(2017, 2025)]
    rate = ins_y.groupby("establishment_id").n_violations.mean()
    if len(sp):
        sp["pred_rate"] = sp.pred.map(rate)
        sp["succ_rate"] = sp.succ.map(rate)
        ok = sp.dropna(subset=["pred_rate", "succ_rate"])
        rho, p = stats.spearmanr(ok.pred_rate, ok.succ_rate) if len(ok) > 2 else (np.nan, np.nan)
        wil = stats.wilcoxon(ok.pred_rate, ok.succ_rate) if len(ok) > 10 and (ok.pred_rate != ok.succ_rate).any() else None
        prop = {"addresses_with_2plus_establishments": int((addr_multi >= 2).sum()),
                "addresses_total": int(len(addr_multi)),
                "sequential_predecessor_successor_pairs": int(len(sp)),
                "pairs_with_rates": int(len(ok)),
                "spearman_rho_pred_vs_succ_rate": round(float(rho), 3), "spearman_p": float(p),
                "median_rate_predecessor": round(float(ok.pred_rate.median()), 2),
                "median_rate_successor": round(float(ok.succ_rate.median()), 2),
                "wilcoxon_p": float(wil.pvalue) if wil is not None else None,
                "examples": ok.sample(min(8, len(ok)), random_state=3)[["address", "pred_name", "succ_name", "pred_rate", "succ_rate"]].round(2).to_dict("records")}
    else:
        prop = {"addresses_with_2plus_establishments": int((addr_multi >= 2).sum()), "pairs": 0}
    save("property", prop)

    # --- Reporting / inspection frequency bias ---
    y = insp[insp.analysis_year.between(2017, 2025)].copy()
    per_year = y.groupby(["establishment_id", "analysis_year"]).size()
    freq = per_year.value_counts().sort_index().head(10)
    y = y.sort_values(["establishment_id", "inspection_date"])
    y["gap_prev"] = y.groupby("establishment_id").inspection_date.diff().dt.days
    y["prev_viol"] = y.groupby("establishment_id").n_violations.shift(1)
    y["follow_up_60d"] = (y.gap_prev <= 60)
    fu = y.groupby("follow_up_60d").agg(inspections=("n_violations", "size"), mean_violations=("n_violations", "mean"))
    # Establishments inspected more often in a year: do they have higher counts?
    yy = per_year.reset_index(name="n_insp").merge(
        y.groupby(["establishment_id", "analysis_year"]).n_violations.mean().reset_index(name="mean_viol"),
        on=["establishment_id", "analysis_year"])
    rho_f, p_f = stats.spearmanr(yy.n_insp, yy.mean_viol)
    reporting = {"inspections_per_establishment_year_distribution": {int(k): int(v) for k, v in freq.items()},
                 "share_establishment_years_with_1_inspection": round(float((per_year == 1).mean()), 3),
                 "follow_up_within_60d": {str(k): {"inspections": int(v.inspections), "mean_violations": round(float(v.mean_violations), 2)} for k, v in fu.iterrows()},
                 "spearman_inspections_vs_mean_violations": round(float(rho_f), 3), "spearman_p": float(p_f),
                 "inspection_counts_by_month_2017_2025": y.groupby(y.inspection_date.dt.month).size().to_dict()}
    save("reporting", reporting)

    # --- Negative binomial regression on inspection counts (2017-2022, zero-violation inspections observed) ---
    import sys
    sys.path.insert(0, str(ROOT / "analysis"))
    from eda import brand_table  # same brand definition as the chains analysis
    eb, _ = brand_table(est)
    chain_map = eb.set_index("establishment_id").chain
    est_name = est.set_index("establishment_id").name.fillna("")
    r = insp[insp.analysis_year.between(2017, 2022)].copy()
    r["chain"] = r.establishment_id.map(chain_map).notna().astype(int)
    X = pd.get_dummies(r.analysis_year.astype(int), prefix="y", drop_first=True).astype(float)
    X["chain"] = r.chain.values
    X = sm.add_constant(X)
    X.index = r.index
    try:
        m = sm.NegativeBinomial(r.n_violations.astype(float), X).fit(disp=0, maxiter=200)
        coefs = pd.DataFrame({"coef": m.params, "p": m.pvalues})
        coefs.index = ["intercept" if t == "const" else t for t in coefs.index]
        coefs["rate_ratio"] = np.exp(coefs.coef)
        ci = np.exp(m.conf_int())
        coefs["rr_lo"], coefs["rr_hi"] = ci[0], ci[1]
        reg = {"model": "NegativeBinomial(NB2) violations per inspection ~ year FE + chain brand",
               "n": int(len(r)), "alpha": round(float(m.params.get("alpha", np.nan)), 4),
               "coefficients": coefs.round(4).reset_index().rename(columns={"index": "term"}).to_dict("records"),
               "note": "Chain = first-word brand shared by >=5 establishments; heuristic, not a verified franchise list."}
    except Exception as ex:  # noqa: BLE001
        reg = {"error": str(ex)}
    save("regression", reg)

    # --- Outliers: establishment mean rates (robust z) and extreme inspections ---
    ee = y.groupby("establishment_id").agg(inspections=("n_violations", "size"), mean_viol=("n_violations", "mean"),
                                          total=("n_violations", "sum")).reset_index()
    ee = ee[ee.inspections >= 3]
    med = ee.mean_viol.median(); mad = (ee.mean_viol - med).abs().median() * 1.4826
    ee["robust_z"] = ((ee.mean_viol - med) / mad).round(2)
    ee["name"] = ee.establishment_id.map(est_name)
    top = ee.sort_values("robust_z", ascending=False).head(10)
    ext = insp.sort_values("n_violations", ascending=False).head(10)[["establishment_id", "inspection_date", "n_violations", "name_norm", "address_norm"]]
    ext["inspection_date"] = ext.inspection_date.astype(str)
    save("outliers", {"robust_center": round(float(med), 2), "robust_scale_mad": round(float(mad), 2),
                      "top_establishments_by_robust_z": top.to_dict("records"),
                      "most_violations_single_inspection": ext.to_dict("records")})
    print("property:", {k: v for k, v in prop.items() if k != "examples"})
    print("reporting share 1-insp est-years:", reporting["share_establishment_years_with_1_inspection"], "followup:", reporting["follow_up_within_60d"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
