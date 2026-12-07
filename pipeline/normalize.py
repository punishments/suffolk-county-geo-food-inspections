"""Pure normalization helpers. Every function is deterministic and unit-tested (tests/)."""
from __future__ import annotations

import re

NULL_TOKENS = {"", "NULL", "NONE", "N/A", "NA", "NAN"}

# Ordered longest-first so "AVENUE" is replaced before "AVE" logic could interfere.
_ADDR_ABBR = [
    (r"\bAVENUE\b", "AVE"), (r"\bSTREET\b", "ST"), (r"\bROAD\b", "RD"),
    (r"\bHIGHWAY\b", "HWY"), (r"\bBOULEVARD\b", "BLVD"), (r"\bDRIVE\b", "DR"),
    (r"\bLANE\b", "LN"), (r"\bPLACE\b", "PL"), (r"\bCOURT\b", "CT"),
    (r"\bPARKWAY\b", "PKWY"), (r"\bTERRACE\b", "TER"), (r"\bCIRCLE\b", "CIR"),
    (r"\bSQUARE\b", "SQ"), (r"\bNORTH\b", "N"), (r"\bSOUTH\b", "S"),
    (r"\bEAST\b", "E"), (r"\bWEST\b", "W"), 
    (r"\bROUTE\b", "RT"), (r"\bCENTER\b", "CTR"), (r"\bPLAZA\b", "PLZ"),
]
# Unit designators: remove the designator and whatever follows it.
_UNIT_RE = re.compile(r"\s(?:#|APT|UNIT|BLDG|BUILDING|SHOP|STORE|SPC|SPACE|FL|FLOOR|LOT|SUITE|STE)\s*[\w\-]*\b.*$")


def is_null(value) -> bool:
    if value is None:
        return True
    try:
        import math
        if isinstance(value, float) and math.isnan(value):
            return True
    except Exception:  # pragma: no cover
        pass
    return str(value).strip().upper() in NULL_TOKENS


def clean_text(value) -> str | None:
    """Strip control characters, CR/LF and wrapping quotes; keep the original text elsewhere."""
    if is_null(value):
        return None
    s = str(value).replace("\r", " ").replace("\n", " ").strip()
    s = s.strip('"').strip()
    s = re.sub(r"\s+", " ", s)
    return s or None


def normalize_name(value) -> str | None:
    s = clean_text(value)
    if s is None:
        return None
    s = s.upper().replace("&", " AND ").replace("'", "")
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


def normalize_address(value) -> str | None:
    s = clean_text(value)
    if s is None:
        return None
    s = s.upper().replace(".", " ").replace(",", " ").replace("#", " # ")
    s = re.sub(r"\s+", " ", s).strip()
    s = _UNIT_RE.sub("", " " + s + " ").strip()
    for pat, rep in _ADDR_ABBR:
        s = re.sub(pat, rep, s)
    s = re.sub(r"[^A-Z0-9 \-/]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


def normalize_city(value) -> str | None:
    s = clean_text(value)
    if s is None:
        return None
    s = re.sub(r"[^A-Z0-9 ]", " ", s.upper())
    return re.sub(r"\s+", " ", s).strip() or None


def normalize_zip(value) -> tuple[str | None, str]:
    """Return (zip5, flag). Repairs leading-zero loss (e.g. '6390' -> '06390', Fishers Island)."""
    if is_null(value):
        return None, "missing"
    s = str(value).strip()
    if re.fullmatch(r"\d{5}", s):
        return s, "ok"
    if re.fullmatch(r"\d{5}-\d{4}", s):
        return s[:5], "zip_plus4_trimmed"
    if re.fullmatch(r"\d{4}", s):
        return s.zfill(5), "leading_zero_repaired"
    return None, "invalid_format"


def is_suffolk_zip(zip5: str | None) -> bool:
    # Suffolk County NY ZIPs span 11701-11980 plus Fishers Island 06390 (CT ZIP serving NY).
    if not isinstance(zip5, str):
        return False
    return ("11701" <= zip5 <= "11980") or zip5 == "06390"


def section_family(raw: str | None) -> str:
    if raw is None:
        return "NULL"
    r = raw.strip()
    if re.match(r"^(760-|\d{3,4}-\d)", r) or r.startswith("\r\n760"):
        return "SC-760 (food service code)"
    if r.startswith("SC Admin") or "Ch. 700" in r or "Ch. 558" in r:
        if "558" in r:
            return "SC Admin Ch. 558"
        return "SC Admin Ch. 700"
    if r.startswith("NYS"):
        return "NYS Public Health Law"
    if re.match(r"^\d{2}-\d{4}", r):
        return "SC-760 (truncated prefix)"
    return "Other"


_SEC_TOKEN = re.compile(r"(\d{2,4}-\d{1,4}(?:\.[0-9A-Za-z]+)*)")
_SEC_NYS = re.compile(r"Sec\.\s*([0-9A-Za-z\-\.]+)")


def parse_section(raw_section, raw_text) -> tuple[str | None, str]:
    """Return (normalized section, parse_status). The raw field is authoritative; the text
    citation is used only when the field is truncated or unparseable."""
    fam = section_family(clean_text(raw_section))
    s = clean_text(raw_section)
    if s is None:
        t = clean_text(raw_text)
        if t:
            m = _SEC_TOKEN.match(t)
            if m:
                return m.group(1), "from_text_prefix"
        return None, "no_section"
    if fam == "SC-760 (food service code)" or fam == "SC-760 (truncated prefix)":
        m = _SEC_TOKEN.search(s)
        if m:
            tok = m.group(1)
            if fam.endswith("(food service code)"):
                return tok, "ok"
            # Source dropped the leading '7' of the 760- prefix (e.g. '60-1365.1').
            return "7" + tok, "repaired_missing_leading_digit"
    if s.startswith("SC Admin Cod") or s.startswith("NYS Public H") or s.startswith("SCLL"):
        t = clean_text(raw_text) or ""
        m = _SEC_NYS.search(t) or _SEC_NYS.search(s)
        if m:
            return m.group(1).rstrip("."), "from_text_citation"
        return s[:40], "truncated_unparsed"
    m = _SEC_NYS.search(s) or _SEC_TOKEN.search(s)
    if m:
        return m.group(1).rstrip("."), "ok"
    return s[:40], "unparsed"
