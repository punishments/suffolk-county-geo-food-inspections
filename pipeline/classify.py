"""Rule-based violation classification (taxonomy/taxonomy.json).

Precedence for the primary category:
  1. Narrative pest evidence (UPPERCASE, case-sensitive): an observed rodent / cockroach / fly mention
     in the inspector's narrative overrides the section category, because it names the pest directly.
  2. Section rule from the regulatory citation (first matching rule in taxonomy.json).
  3. Keyword fallback on the lowercase description (score = number of distinct patterns matched).
  4. Unclassified.
Confidence: high = section rule (agreeing with narrative evidence if present);
            medium = keyword fallback with >=2 pattern hits or narrative evidence without section agreement;
            low = keyword fallback with one hit; none = Unclassified.
Pest subtype (pest-related rows only): pesticide_misuse > observed_pest_activity > conducive_condition >
  preventive_deficiency. Original text is never modified.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import warnings

warnings.filterwarnings("ignore", message="This pattern is interpreted as a regular expression")

ROOT = Path(__file__).resolve().parents[1]
TAX = json.loads((ROOT / "taxonomy" / "taxonomy.json").read_text())
STD = ROOT / "data" / "standardized"
PEST_PRODUCT_RE = (r"\b(?:ANT AND |ANTS AND )?(?:ROACHES?|ROACH|RATS?|RODENTS?|FLY|FLIES|INSECTS?|MOTHS?|GNATS?)"
                   r"\s+(?:KILLERS?|SPRAYS?|POISONS?|BAITS?|TRAPS?|REPELLENTS?|GLUE|STRIPS?|PRODUCTS?)\b")
PEST_CATS = {"Rodents", "Cockroaches", "Flies and other insects", "Pest prevention", "Pesticide application"}


def _section_category(section: pd.Series) -> pd.Series:
    out = pd.Series(None, index=section.index, dtype=object)
    s = section.fillna("")
    for pat, cat in TAX["section_rules"]:
        hit = out.isna() & s.str.contains(pat, regex=True)
        out[hit] = cat
    return out


def _keyword_category(text_lower: pd.Series) -> tuple[pd.Series, pd.Series]:
    scores = {}
    for cat, pats in TAX["keyword_rules"]:
        cnt = pd.Series(0, index=text_lower.index)
        for p in pats:
            cnt += text_lower.str.contains(p, regex=True).astype(int)
        scores[cat] = cnt
    mat = pd.DataFrame(scores)
    best = mat.idxmax(axis=1)
    best_n = mat.max(axis=1)
    cat = best.where(best_n > 0, None)
    return cat, best_n


def classify(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    text = df["violation_text_clean"].fillna("")
    text_lower = text.str.lower()

    # 1. Section rules (regulatory citation)
    sec_cat = _section_category(df["section_norm"])
    # Pesticide-use provisions inside the pest-prevention section (760-1356.x) are pesticide rules.
    pest_sec = df["section_norm"].fillna("").str.match(r"^760-1356")
    pest_sec_pesticide = pest_sec & text.str.contains(r"pesticide|insecticide|rodenticide|bait station", case=False, regex=True)
    sec_cat = sec_cat.mask(pest_sec_pesticide, "Pesticide application")
    # 2. Keyword fallback on description
    kw_cat, kw_n = _keyword_category(text_lower.str.slice(0, 400))
    kw_cat = kw_cat.where(sec_cat.isna())

    # 3. Narrative pest evidence (case-sensitive, uppercase). Product names such as
    #    "ANT AND ROACH KILLER" or "FLY SPRAY" are chemicals, not pest sightings, so they are removed first.
    pest_terms = TAX["pest_evidence_patterns"]
    text_ev = text.str.replace(PEST_PRODUCT_RE, " ", regex=True)
    evidence = pd.Series(None, index=df.index, dtype=object)
    terms_found = pd.Series("", index=df.index, dtype=object)
    for cat in ["Rodents", "Cockroaches", "Flies and other insects"]:
        m = text_ev.str.contains(pest_terms[cat], regex=True, case=True)
        evidence[m & evidence.isna()] = cat
        terms_found[m] = terms_found[m] + cat + ";"
    pesticide_ev = text_ev.str.contains(pest_terms["pesticide"], regex=True, case=True)
    # Conducive conditions are read from the UPPERCASE narrative only; the lowercase regulatory text of
    # 760-1356.1 mentions 'harborage' and would otherwise flag every row.
    conducive_ev = text_ev.str.contains(pest_terms["conducive"], regex=True, case=True)
    preventive_ev = text.str.contains(pest_terms["preventive"], regex=True, case=True) | \
        text_lower.str.contains(r"pest control|insect control|pest-?proof", regex=True)

    # Assemble primary category
    primary = evidence.copy()
    method = pd.Series("narrative_pest_evidence", index=df.index, dtype=object).where(evidence.notna(), None)
    use_sec = primary.isna() & sec_cat.notna()
    primary[use_sec] = sec_cat[use_sec]
    method[use_sec] = "section_rule"
    use_kw = primary.isna() & kw_cat.notna()
    primary[use_kw] = kw_cat[use_kw]
    method[use_kw] = "keyword_fallback"
    primary = primary.fillna("Unclassified")
    method = method.fillna("none")

    # Confidence
    conf = pd.Series("none", index=df.index, dtype=object)
    conf[method == "section_rule"] = "high"
    agree = (method == "narrative_pest_evidence") & (sec_cat.notna()) & (sec_cat == primary)
    conf[(method == "narrative_pest_evidence")] = "medium"
    conf[agree] = "high"
    conf[(method == "keyword_fallback") & (kw_n >= 2)] = "medium"
    conf[(method == "keyword_fallback") & (kw_n == 1)] = "low"

    # Pest-related flag and subtype
    pest_related = primary.isin(PEST_CATS) | pest_sec | evidence.notna()
    pest_class = pd.Series(None, index=df.index, dtype=object)
    is_pest = pest_related & df["is_zero_violation_marker"].eq(False)
    pest_class[is_pest & (primary.eq("Pesticide application") | pesticide_ev)] = "pesticide_misuse"
    obs = is_pest & evidence.notna() & pest_class.isna()
    pest_class[obs] = "observed_pest_activity"
    cond = is_pest & pest_class.isna() & conducive_ev
    pest_class[cond] = "conducive_condition"
    prev = is_pest & pest_class.isna() & (preventive_ev | primary.eq("Pest prevention") | pest_sec)
    pest_class[prev] = "preventive_deficiency"

    df["section_category"] = sec_cat
    df["category"] = primary
    df["category_method"] = method
    df["category_confidence"] = conf
    df["pest_related"] = is_pest
    df["pest_class"] = pest_class
    df["pest_evidence_terms"] = terms_found.str.rstrip(";").replace("", None)
    df["severity_tier"] = None  # no authoritative severity field in source; weighting disabled
    df.loc[df["is_zero_violation_marker"], ["category", "category_method", "category_confidence"]] = [
        "No violation (inspection marker)", "zero_violation_marker", "not_applicable"]
    return df


def main() -> int:
    v = pd.read_parquet(STD / "source_rows.parquet")
    out = classify(v)
    out.to_parquet(STD / "violations.parquet", index=False)
    print("rows", len(out))
    print(out.category.value_counts().to_string())
    print(out.category_method.value_counts().to_string())
    print(out.category_confidence.value_counts().to_string())
    print(out.pest_class.value_counts(dropna=True).to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
