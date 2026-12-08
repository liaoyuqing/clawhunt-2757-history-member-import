"""Field-level validation and normalisation shared by the import pipeline.

The credit-code rule follows GB 32100-2015: 18 characters from a 31-symbol
alphabet plus a modulo-31 check character. Codes must be upper case; lower
case letters are reported as illegal characters instead of being silently
folded, because a lower-case code usually means a copy/paste defect.
"""
from __future__ import annotations

import re
from datetime import date, datetime

CREDIT_CODE_ALPHABET = "0123456789ABCDEFGHJKLMNPQRTUWXY"
CREDIT_CODE_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)
PHONE_PATTERN = re.compile(r"^1[3-9]\d{9}$")


class PhoneFormatError(ValueError):
    """Raised when a non-empty phone value cannot be normalised."""


def normalize_text(value: object) -> str:
    """Strip regular/full-width spaces and collapse inner whitespace."""
    if value is None:
        return ""
    text = str(value).replace("\u3000", " ")
    return re.sub(r"\s+", " ", text).strip()


def credit_code_problem(code: str) -> str | None:
    """Return a human-readable problem for *code*, or ``None`` when valid."""
    text = normalize_text(code)
    if not text:
        return "统一社会信用代码为空"
    if len(text) != 18:
        return f"统一社会信用代码长度应为 18 位，实际 {len(text)} 位"
    illegal = sorted({char for char in text if char not in CREDIT_CODE_ALPHABET})
    if illegal:
        return "统一社会信用代码含非法字符：" + "、".join(illegal) + "（须为 GB 32100 大写字符集）"
    total = sum(
        CREDIT_CODE_ALPHABET.index(char) * weight
        for char, weight in zip(text[:17], CREDIT_CODE_WEIGHTS)
    )
    expected = CREDIT_CODE_ALPHABET[(31 - total % 31) % 31]
    if expected != text[17]:
        return f"统一社会信用代码校验位不匹配（期望 {expected}，实际 {text[17]}）"
    return None


def credit_code_is_valid(code: str) -> bool:
    return credit_code_problem(code) is None


def normalize_phone(raw: object) -> str | None:
    """Return an 11-digit mainland mobile number, or ``None`` when empty."""
    text = normalize_text(raw)
    if not text:
        return None
    text = re.sub(r"[\s\-()]", "", text)
    if text.startswith("+86"):
        text = text[3:]
    elif text.startswith("0086"):
        text = text[4:]
    elif text.startswith("86") and len(text) == 13:
        text = text[2:]
    if not PHONE_PATTERN.match(text):
        raise PhoneFormatError(f"手机号格式不合法：{text}")
    return text


def normalize_date(raw: object) -> str | None:
    """Return an ISO ``YYYY-MM-DD`` date, or ``None`` when empty."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date().isoformat()
    if isinstance(raw, date):
        return raw.isoformat()
    text = normalize_text(raw)
    if not text:
        return None
    text = text.replace("/", "-").replace(".", "-")
    for pattern in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y%m%d"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"日期格式不合法：{text}")


def normalize_bool(raw: object) -> bool:
    return normalize_text(raw) in {"是", "true", "True", "TRUE", "1", "y", "Y"}
