"""Unit tests for the field validators (GB 32100 check digit, phone, date)."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from memberspace.validators import (
    PhoneFormatError,
    credit_code_is_valid,
    credit_code_problem,
    normalize_bool,
    normalize_date,
    normalize_phone,
    normalize_text,
)

# GB 32100 example code: 18 characters, valid check digit.
VALID_CODE = "91320594MA1NQR8C4M"


def test_valid_credit_code_passes() -> None:
    assert credit_code_problem(VALID_CODE) is None
    assert credit_code_is_valid(VALID_CODE)


def test_short_credit_code_reports_the_actual_length() -> None:
    problem = credit_code_problem(VALID_CODE[:17])
    assert problem == "统一社会信用代码长度应为 18 位，实际 17 位"


def test_illegal_characters_are_listed() -> None:
    problem = credit_code_problem("91320594MA1NQR8C4I")
    assert problem is not None and "非法字符：I" in problem
    assert credit_code_problem("91320594ma1nqr8c4b").startswith("统一社会信用代码含非法字符")


def test_wrong_check_digit_is_reported() -> None:
    broken = VALID_CODE[:-1] + ("0" if VALID_CODE[-1] != "0" else "1")
    problem = credit_code_problem(broken)
    assert problem is not None and "校验位不匹配" in problem
    assert "期望 M" in problem and f"实际 {broken[-1]}" in problem


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("13800138000", "13800138000"),
        ("+86 138 0013 8000", "13800138000"),
        ("0086-138-0013-8000", "13800138000"),
        ("8613800138000", "13800138000"),
        ("  13800138000  ", "13800138000"),
        (None, None),
        ("", None),
    ],
)
def test_phone_normalisation(raw, expected) -> None:
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize("bad", ["12800138000", "1380013800", "010-88886666", "abc"])
def test_invalid_phone_raises(bad: str) -> None:
    with pytest.raises(PhoneFormatError):
        normalize_phone(bad)


def test_dates_accept_common_legacy_formats() -> None:
    assert normalize_date(date(2023, 5, 6)) == "2023-05-06"
    assert normalize_date(datetime(2023, 5, 6, 8, 30)) == "2023-05-06"
    assert normalize_date("2023/5/6") == "2023-05-06"
    assert normalize_date("2023.05.06") == "2023-05-06"
    assert normalize_date("20230506") == "2023-05-06"
    assert normalize_date(None) is None
    with pytest.raises(ValueError):
        normalize_date("2023年5月6日")


def test_bool_and_text_helpers() -> None:
    assert normalize_bool("是") is True
    assert normalize_bool("否") is False
    assert normalize_bool(None) is False
    assert normalize_text("  星澜\u3000智能  ") == "星澜 智能"
    assert normalize_text(None) == ""
