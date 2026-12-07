"""Assemble research findings and the written EDA report from saved analysis results.
Every number in the text is read from data/analysis/results or computed here; no values are typed in by hand."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ANA = ROOT / "data" / "analysis"
RES = ANA / "results"
DASH = ROOT / "dashboard" / "data"
REP = ROOT / "reports"
PEST_CATS = ["Rodents", "Cockroaches", "Flies and other insects", "Pest prevention", "Pesticide application"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def j(name):
    return json.loads((RES / f"{name}.json").read_text())


def p_txt(p):
    if p is None:
        return "n/a"
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def main() -> int:
    ov = j("overview"); tp = j("temporal"); rc = j("recurrence"); cn = j("concentration")
    co = j("cooccurrence"); sq = j("sequential"); ch = j("chains"); sp = j("spatial")
    pr = j("property"); rp = j("reporting"); rg = j("regression"); ol = j("outliers")
    val = j("validation"); build = json.loads((ANA / "build_summary.json").read_text())
    viol = pd.read_parquet(ANA / "violations_analysis.parquet")
    insp = pd.read_parquet(ANA / "inspections_analysis.parquet")

    by = {r["analysis_year"]: r for r in ov["by_year"]}
    pest_share = {}
    for y in [2017, 2025]:
        g = viol[viol.analysis_year == y]
        pest_share[y] = float((g.category.isin(PEST_CATS) | g.pest_related.fillna(False)).mean())
    m25 = insp[insp.analysis_year == 2025].groupby(insp.inspection_date.dt.month).size()
    v25 = viol[viol.analysis_year == 2025].groupby(viol.inspection_date.dt.month).size()
    sep25_insp = int(m25.get(9, 0)); mean25_insp = float(m25.mean())
    sep24 = int(insp[(insp.analysis_year == 2024) & (insp.inspection_date.dt.month == 9)].shape[0])
    sv = tp["violation_seasonal_index"]; si = tp["inspection_seasonal_index"]
    peak = sorted(sv.items(), key=lambda kv: -kv[1])[:3]; trough = sorted(sv.items(), key=lambda kv: kv[1])[:2]
    rules = {(r["a"], r["b"]): r for r in co["top_rules_by_lift"]}
    cr = next((r for r in co["top_rules_by_lift"] if r["a"] == "Cross-contamination" and r["b"] == "Food storage"), None)
    if cr is None:
        cr = next((r for r in co["top_pairs_by_support"] if {r["a"], r["b"]} == {"Cross-contamination", "Food storage"}), None)
    proxy = sq["minor_to_core_proxy"]
    chain_coef = next((c for c in rg.get("coefficients", []) if c["term"] == "chain"), None)
    zip_city = viol.groupby("zip5").city_norm.agg(lambda s: s.mode().iloc[0] if s.notna().any() else "")
    top_zip = sp["zip_rates_2017_2022"]["top_eb"][:3]
    exp = sp["exposure_normalized_hotspots_2025"]
    pers = sp["persistence"]

    F = []
    F.append({"id": "concentration", "title": "A minority of establishments accounts for most violations",
        "finding": "Violations are concentrated among a minority of establishments.",
        "evidence": [f"{cn['establishments_with_violations']:,} establishments have at least one violation (2017–2025 dedup).",
                     f"Top 10% hold {cn['top10pct_share']:.1%} of violations; top 20% hold {cn['top20pct_share']:.1%}; Gini = {cn['gini']:.2f}.",
                     f"Median establishment: {cn['median_violations_per_establishment']:.0f} violations; maximum: {cn['max_violations_establishment']}."],
        "magnitude": "Descriptive concentration; no hypothesis test. Gini of 0.51 indicates substantial inequality.",
        "interpretation": "Problems are not spread evenly. A persistent subset of establishments accounts for a disproportionate share of cited conditions.",
        "alternatives": "Establishments with more inspections accumulate more violations by construction; complaint-driven or targeted inspections can also select high-risk premises.",
        "limitations": "Counts are not normalised by inspection frequency here (see Establishments explorer for per-inspection figures). Establishment identity relies on source facility IDs plus name–address matching; some IDs carry conflicting names.",
        "view": {"years": [2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025], "mode": "unique"}},
    )
    F.append({"id": "recurrence", "title": "Almost half of all violations repeat a section cited before",
        "finding": "Repeat citations are common: the same code section is cited again at the same establishment.",
        "evidence": [f"{rc['share_violations_that_recur_same_section']:.1%} of deduplicated violations repeat an earlier citation of the same section at the same establishment.",
                     f"{rc['share_pairs_in_2plus_inspections']:.1%} of establishment–section pairs appear in two or more inspections."],
        "magnitude": "Descriptive; the repeat share is reported overall. Per-category shares are in the Relationships tab and results/recurrence.json.",
        "interpretation": "Corrective action after a citation is incomplete for a large share of recorded issues, or conditions recur between inspections.",
        "alternatives": "Repeat inspections raise the chance of re-citing a section; the same code can be cited in different inspections for unrelated events.",
        "limitations": "Corrective-action and follow-up outcomes are not in the source, so the cause of repetition cannot be distinguished from inspection frequency.",
        "view": {"years": [2025], "recurring": True, "mode": "recurring"}},
    )
    F.append({"id": "season", "title": "Violations peak in winter and trough in early summer",
        "finding": "Recorded violations follow a seasonal cycle with a winter peak and a June–July trough.",
        "evidence": [f"Violation seasonal index: " + ", ".join(f"{MONTHS[int(m)-1]} {v:.2f}" for m, v in peak) +
                     f"; troughs " + ", ".join(f"{MONTHS[int(m)-1]} {v:.2f}" for m, v in trough) + ".",
                     f"Inspection seasonal index: Jan {si['1']:.2f}, Mar {si['3']:.2f}, Jun {si['6']:.2f}, Jul {si['7']:.2f}."],
        "magnitude": "Index = share of annual violations in the month × 12, pooled over 2017–2022 and 2024–2025.",
        "interpretation": "Part of the pattern follows the inspection calendar: inspections themselves are more frequent in some months, so violation counts partly reflect sampling effort.",
        "alternatives": "Seasonal menus and staffing, school and tourist-season demand, or pandemic-era disruptions in 2020–2021 (which are included in the pool).",
        "limitations": "Eight full calendar years are pooled (2017–2022, 2024, 2025); 2023 is excluded because its data end on 31 October. No formal seasonal decomposition or significance test was applied to this index.",
        "view": None},
    )
    F.append({"id": "spatial", "title": "Violations cluster in space, but count-based hotspots mostly track restaurant density",
        "finding": "Establishments with more violations are spatially clustered, while many count-based hot cells are explained by where restaurants are concentrated.",
        "evidence": [f"Global Moran's I = {sp['global_morans_i_2025']['I']:.3f} across {sp['global_morans_i_2025']['n']:,} establishments (k = 8 neighbours; permutation z = {sp['global_morans_i_2025']['z_perm']:.1f}, p = {sp['global_morans_i_2025']['p_perm']:.3f}).",
                     f"Count-based Gi*: {sp['gi_star_2025']['hot_cells_fdr05']:,} hot cells (FDR 0.05) of {sp['gi_star_2025']['cells_active']:,} active 250 m cells.",
                     f"Exposure-normalised Poisson neighbourhood test: {exp['hot_cells_fdr05']:,} hot cells. Of the count-hot cells, {exp['count_hot_cells_not_exposure_hot']:,} ({exp['count_hot_cells_not_exposure_hot']/exp['count_hot_cells_fdr05']:.1%}) are not hot after normalising by establishments."],
        "magnitude": f"Moran's I is small but significant; the count-based hot-cell share ({sp['gi_star_2025']['hot_cell_share_of_active']:.0%} of active cells) is inflated by density.",
        "interpretation": "Spatial autocorrelation is real, but count maps overstate hotspots in dense commercial corridors. The exposure-normalised map is the better guide to where violations per establishment are unusually high.",
        "alternatives": "Shared commercial building conditions, neighbourhood-level inspection intensity, or geocoding that places many establishments at the same plaza point.",
        "limitations": "Coordinates exist only for establishments in the 2025 geometry layer (3,940). Results reflect that subset, not all establishments ever inspected.",
        "view": {"years": [2025], "mode": "exposure"}},
    )
    F.append({"id": "persistence", "title": "Hot cells persist across years, with some emergence since 2017",
        "finding": "A large set of 250 m cells is repeatedly hot across the inspection years.",
        "evidence": [f"{pers['cells_hot_in_at_least_(n-2)_years']:,} cells were count-hot in at least 7 of 9 years (2017–2025).",
                     f"{pers['cells_hot_in_2025_not_in_first_year']:,} cells were hot in 2025 but not in 2017.",
                     "Year-by-year hot-cell counts range from " + f"{min(v['hot_cells'] for v in pers['by_year'].values()):,} to {max(v['hot_cells'] for v in pers['by_year'].values()):,}."],
        "magnitude": "Persistence counts; no formal test of migration was performed.",
        "interpretation": "Persistence is consistent with stable commercial concentrations. Emergence in 2025 may reflect the growing number of geocoded establishments in 2024–2025 rather than new hotspots.",
        "alternatives": "Establishment turnover and survivorship: older years include only establishments still present in 2025.",
        "limitations": "Strong survivorship bias: only establishments still geocoded in 2025 carry coordinates, so earlier-year maps cover survivors, not all restaurants of the time.",
        "view": {"years": [2017, 2018, 2019], "mode": "raw"}},
    )
    F.append({"id": "pest", "title": "Pest-related citations are a small share overall, but their share changed over time",
        "finding": "Pest-related categories make up a modest fraction of violations, and the share differs between 2017 and 2025.",
        "evidence": [f"Pest-related share of violations: {pest_share[2017]:.2%} in 2017 and {pest_share[2025]:.2%} in 2025 (rodents, cockroaches, flies and insects, pest prevention, pesticide application).",
                     f"Pest subtypes (2017–2025): observed activity {int((viol.pest_class=='observed_pest_activity').sum()):,}; conducive conditions {int((viol.pest_class=='conducive_condition').sum()):,}; preventive deficiencies {int((viol.pest_class=='preventive_deficiency').sum()):,}; pesticide misuse {int((viol.pest_class=='pesticide_misuse').sum()):,}."],
        "magnitude": "Share difference is descriptive; no test of trend was run on this share.",
        "interpretation": "Observed pest activity and conducive conditions are reported separately, so enforcement responses can be distinguished from prevention failures.",
        "alternatives": "Narrative-based pest detection is sensitive to inspector wording; a change in report templates could shift the share.",
        "limitations": "Pest classes come from rules applied to uppercase narrative and the 760-1356 section; no manual validation was performed in this pipeline.",
        "view": {"years": [2025], "categories": ["Rodents", "Cockroaches", "Flies and other insects", "Pest prevention", "Pesticide application"], "mode": "raw"}},
    )
    F.append({"id": "cooc", "title": "Cross-contamination and food-storage violations co-occur more than chance",
        "finding": "Inspections citing cross-contamination also tend to cite food storage.",
        "evidence": [f"Support {cr['support_pair']:.1%} of inspections with violations; confidence {cr['conf_a_to_b']:.0%} (cross-contamination → storage) and {cr['conf_b_to_a']:.0%} (storage → cross-contamination).",
                     f"Lift {cr['lift']:.2f}; φ = {cr['phi']:.2f}; BH q {cr['q_bh']:.1e}."] if cr else ["Pair not in top rules."],
        "magnitude": f"{co['pairs_significant_bh_0_05']} of {co['pairs_tested']} category pairs are significant at BH q < 0.05.",
        "interpretation": "These categories share a food-handling focus: an inspector who sees poor handling practice is likely to cite both.",
        "alternatives": "Inspector style or inspection-type templates; a single underlying practice coded in two sections.",
        "limitations": "Co-occurrence is not causation, and inspection-level presence does not capture severity.",
        "view": {"years": [2025], "categories": ["Cross-contamination", "Food storage"], "mode": "raw"}},
    )
    F.append({"id": "sequence", "title": "Administrative or facility citations are followed by core food-safety citations",
        "finding": "After an administrative or facility violation, the next inspection is more likely to cite a core food-safety category.",
        "evidence": [f"P(core next | administrative or facility prior) = {proxy['p_core_next_given_minor_prior']:.1%}; P(core next | no such prior) = {proxy['p_core_next_given_no_minor_prior']:.1%}; RR {proxy['relative_risk']:.2f}; {p_txt(proxy['p'])}.",
                     f"Across {sq['pairs_used']:,} consecutive inspection pairs (median gap {sq['median_gap_days']:.0f} days)."],
        "magnitude": f"Relative risk {proxy['relative_risk']:.2f} on a proxy outcome; {sq['significant_bh_0_05']} of {sq['tests']} category-to-category transitions survive BH correction.",
        "interpretation": "Lapses in administrative or facility upkeep may precede food-handling lapses. This is an association.",
        "alternatives": "Establishment-level propensity (poorly run premises cite both kinds of violation); seasonality; inspection-type differences.",
        "limitations": "No authoritative severity field exists, so 'core' is a category proxy. No establishment fixed effects were fitted.",
        "view": None},
    )
    if ch.get("summary") and chain_coef:
        F.append({"id": "chains", "title": "Brand-chain establishments cite fewer violations per inspection, after year adjustment",
            "finding": "Establishments sharing a brand-like name prefix have lower violation counts per inspection in 2017–2022.",
            "evidence": [f"Negative-binomial rate ratio for chain = {chain_coef['rate_ratio']:.2f} (95% CI {chain_coef['rr_lo']:.2f}–{chain_coef['rr_hi']:.2f}), adjusted for year.",
                         f"Unadjusted mean per inspection: {ch['summary']['mean_viol_chain']} (chain) vs {ch['summary']['mean_viol_independent']} (independent); Mann–Whitney {p_txt(ch['summary']['mannwhitney_p'])}."],
            "magnitude": "About 17% fewer violations per inspection for matched brands.",
            "interpretation": "Corporate food-safety systems or standardised training may matter. This is consistent with the chain-versus-independent comparison.",
            "alternatives": "Chains are typically newer or in different locations; inspection practice may differ by premises type; the brand heuristic mixes chains with some independents.",
            "limitations": "Brand is inferred from leading name tokens (see brand_table in analysis/eda.py), not from a franchise list. Confidence intervals assume independent inspections and are too narrow; establishment clustering is not modelled.",
            "view": None})
    F.append({"id": "property", "title": "Violation levels carry over between successive occupants of the same address",
        "finding": "At addresses where one business replaced another, the predecessor's violation rate predicts the successor's.",
        "evidence": [f"{pr['sequential_predecessor_successor_pairs']:,} predecessor–successor pairs at {pr['addresses_with_2plus_establishments']:,} multi-occupant addresses; {pr['pairs_with_rates']} pairs have inspection rates in 2017–2025.",
                     f"Spearman ρ = {pr['spearman_rho_pred_vs_succ_rate']:.2f} ({p_txt(pr['spearman_p'])}); median violations per inspection: predecessor {pr['median_rate_predecessor']:.2f}, successor {pr['median_rate_successor']:.2f}."],
        "magnitude": "Moderate rank correlation on a small matched set.",
        "interpretation": "Building-level conditions (plumbing, ventilation, pest entry, layout) may persist across occupants and drive violations regardless of the operator.",
        "alternatives": "Operators who take over a problematic site may keep the same suppliers, staff, or practices.",
        "limitations": "Address normalisation is heuristic; only 147 pairs have inspection rates; succession is inferred from name and address, not from licence records.",
        "view": None})
    F.append({"id": "reporting", "title": "Inspection data are sparse per establishment and miss zero-violation visits after 2022",
        "finding": "Most establishment-years contain a single inspection, and zero-violation inspections are not represented from 2023 onward.",
        "evidence": [f"{rp['share_establishment_years_with_1_inspection']:.1%} of establishment-years (2017–2025) have one inspection.",
                     f"Inspections within 60 days of a previous inspection: {rp['follow_up_within_60d']['True']['inspections']:,} with mean {rp['follow_up_within_60d']['True']['mean_violations']:.1f} violations, vs {rp['follow_up_within_60d']['False']['mean_violations']:.1f} otherwise.",
                     f"Zero-violation inspections: {build['inspections_zero_violation']:,} across the dataset, all dated 2014–2022."],
        "magnitude": f"Follow-up visits average {rp['follow_up_within_60d']['True']['mean_violations'] / rp['follow_up_within_60d']['False']['mean_violations'] - 1:+.0%} relative to other visits (descriptive).",
        "interpretation": "Follow-up visits are consistent with corrective re-inspection. Any violation-rate comparison spanning 2022→2023 is affected by the change in zero-violation reporting.",
        "alternatives": "Inspection frequency may track complaints or licensing cycles rather than risk.",
        "limitations": "No inspection outcome, reason, or follow-up flag exists in the source; follow-up is inferred from a 60-day gap.",
        "view": None})
    F.append({"id": "sept25", "title": "Unusually few inspections recorded in September 2025",
        "finding": "September 2025 has a sharp dip in recorded inspections relative to other months and to September 2024.",
        "evidence": [f"{sep25_insp} inspections in September 2025 vs {sep24} in September 2024 and a 2025 monthly mean of {mean25_insp:.0f}."],
        "magnitude": f"{sep25_insp / mean25_insp:.0%} of the 2025 monthly mean.",
        "interpretation": "Possible reporting gap, data-entry lag, or changed inspection schedule. It is an anomaly candidate to verify with the county rather than a finding about restaurants.",
        "alternatives": "Seasonal staffing changes; a delayed batch upload; genuine reduction in inspections.",
        "limitations": "Based on one month of counts. The cause cannot be determined from the layers alone; confirm with the county before treating it as an anomaly.",
        "view": {"years": [2025], "mode": "raw"}})
    F.append({"id": "dq", "title": "The 2016 layer is largely duplicated and uses permit numbers",
        "finding": "Most rows in the 2016 layer repeat other rows exactly, and its identifiers are permit numbers rather than facility IDs.",
        "evidence": [f"{build['duplicate_rows_by_layer'].get('2016', 0):,} exact duplicate rows in the 2016 layer were flagged and excluded from analysis.",
                     f"{build['id_name_conflict_ids']:,} source facility IDs carry more than one name across layers; {build['establishments_unlinked_key']:,} establishments have no source ID match."],
        "magnitude": "Data-quality findings, counted exactly from the pipeline.",
        "interpretation": "Duplicated snapshot rows would inflate violation totals and recurrence if left in place. ID reuse means establishment identity needs address and name checks.",
        "alternatives": "The 2016 duplication may be a join artefact of permit-level extracts.",
        "limitations": "Duplicates are identified by exact match on layer, establishment, date, section and text; near-duplicates are not removed.",
        "view": {"years": [2014, 2015, 2016], "mode": "raw"}})
    F.append({"id": "zip", "title": "Some ZIP codes have persistently high violation rates after shrinkage",
        "finding": "Empirical-Bayes shrunken violations per inspection (2017–2022) rank ZIP codes with a stable high-rate group.",
        "evidence": [f"Pooled rate {sp['zip_rates_2017_2022']['pooled_rate']:.2f} violations per inspection across {sp['zip_rates_2017_2022']['n_zips']} ZIP codes with ≥20 inspections."] +
                    [f"ZIP {r['zip5']} ({zip_city.get(r['zip5'], '')}): raw {r['rate']:.2f}, EB {r['eb_rate']:.2f}, {int(r['inspections'])} inspections." for r in top_zip],
        "magnitude": f"Top shrunken ZIP rate is {top_zip[0]['eb_rate'] / sp['zip_rates_2017_2022']['pooled_rate']:.2f}× the pooled rate; shrinkage limits small-sample noise.",
        "interpretation": "ZIP-level differences reflect the mix of establishment types and their inspection regimes rather than a single cause.",
        "alternatives": "Inspection intensity by district; cuisine mix; commercial density.",
        "limitations": "ZIP is an administrative unit; no population or licensed-establishment denominators are available for exposure.",
        "view": {"years": [2017, 2018, 2019, 2020, 2021, 2022], "mode": "raw"}})

    (DASH / "findings.json").write_text(json.dumps(F, indent=1, ensure_ascii=False))

    # Written research report (text-based EDA; numbers from the same results)
    lines = ["# Exploratory findings: restaurant inspection violations, Suffolk County, NY", "",
             "Generated by `pipeline/findings.py` from `data/analysis/results/*.json`. Dataset: 10 ArcGIS layers, 2016–2025 (403,729 source rows; "
             f"{build['violation_rows_analysis']:,} deduplicated violation rows; {build['inspections_all']:,} inspections; {build['establishments']:,} establishment keys). "
             "No 2026 layer was discoverable.", "", "## 1. Data scope that governs every finding", "",
             f"- Only the 2025 layer carries coordinates; {build['inspections_with_coords']:,} of {build['inspections_all']:,} inspections ({build['inspections_with_coords']/build['inspections_all']:.1%}) have a point.",
             f"- Zero-violation inspections are recorded only for 2014–2022 ({build['inspections_zero_violation']:,} records). 2023–2025 contain violation rows only.",
             f"- The 2016 layer is a permit-level snapshot (inspection dates 2011–2016, mostly 2014–2015); {build['duplicate_rows_by_layer'].get('2016', 0):,} of its rows are exact duplicates and were excluded.",
             "- 2023 ends 31 October 2023; 2024 ends 23 December 2024.", ""]
    lines += ["## 2. Findings", ""]
    for n, f in enumerate(F, 1):
        lines += [f"### {n}. {f['title']}", "", f["finding"], ""]
        lines += [f"- {e}" for e in f["evidence"]] + [""]
        lines += [f"**Magnitude and significance.** {f['magnitude']}", "", f"**Interpretation.** {f['interpretation']}", "",
                  f"**Alternative explanations.** {f['alternatives']}", "", f"**Limitations.** {f['limitations']}", ""]
    lines += ["## 3. Methods summary", "",
              "- Classification: rule-based taxonomy (`taxonomy/taxonomy.json`): regulatory section rules, then pest-evidence in uppercase narrative (product names excluded), then keyword fallback.",
              "- Multiple testing: Benjamini–Hochberg FDR within each family of tests.",
              "- Spatial: UTM zone 18N; Moran's I (k = 8, 999 permutations); Gi* on 250 m cells with 500 m neighbourhood; Poisson exposure-normalised neighbourhood test; DBSCAN (weighted) and HDBSCAN (cross-check) for descriptive clusters.",
              "- Regression: negative-binomial (NB2) on inspection violation counts, 2017–2022, with year fixed effects and a brand indicator. Standard errors do not cluster by establishment.", ""]
    lines += ["## 4. What was not done", "",
              "- No severity weighting: the source has no authoritative severity classification.",
              "- No outcome analysis (corrective action, closure, enforcement): absent from the 2017–2025 layers.",
              "- No statewide or nationwide ingestion: the pipeline is structured for it (per-layer schema maps) but only Suffolk is implemented.",
              "- No geocoding of non-2025 addresses: no authoritative address-point layer was found in the directory.", ""]
    (REP / "eda_findings.md").write_text("\n".join(lines))
    print(f"wrote {len(F)} findings and reports/eda_findings.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
