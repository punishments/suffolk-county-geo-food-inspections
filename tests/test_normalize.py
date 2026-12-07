import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
from normalize import (is_null, is_suffolk_zip, normalize_address, normalize_name,  # noqa: E402
                       normalize_zip, parse_section, section_family)


@pytest.mark.parametrize("value", [None, "", "NULL", "none", "N/A", "  "])
def test_is_null_tokens(value):
    assert is_null(value)


def test_is_null_keeps_real_values():
    assert not is_null("Joe's Pizza")


def test_zip_leading_zero_repaired():
    assert normalize_zip("6390") == ("06390", "leading_zero_repaired")


def test_zip_plus4_trimmed():
    assert normalize_zip("11701-1234") == ("11701", "zip_plus4_trimmed")


def test_zip_invalid_format_rejected():
    assert normalize_zip("L3R-6B9") == (None, "invalid_format")


def test_zip_missing():
    assert normalize_zip(None) == (None, "missing")


@pytest.mark.parametrize("z,expected", [("11701", True), ("11980", True), ("06390", True),
                                        ("10001", False), ("11981", False), (None, False),
                                        (float("nan"), False)])
def test_is_suffolk_zip(z, expected):
    assert is_suffolk_zip(z) is expected


def test_name_normalization_ampersand_and_apostrophe():
    assert normalize_name("Joe's & Sons") == "JOES AND SONS"


def test_address_suffix_and_unit_removed():
    assert normalize_address("123 Main Street Suite 4") == "123 MAIN ST"


def test_section_truncated_code_repaired_from_family():
    status, fam = parse_section("60-1365.1", "x")[0], section_family("760-1365.1")
    assert status == "760-1365.1"
    assert fam == "SC-760 (food service code)" or fam.startswith("SC-760")


def test_section_valid_code_passes_through():
    assert parse_section("760-1356.1", "")[0] == "760-1356.1"
