"""Parse raw Zomato fields into catalog values."""

from __future__ import annotations

import math
import re

_WHITESPACE = re.compile(r"\s+")
_NON_DIGITS = re.compile(r"[^\d]")
_NEGATIVE_NUMBER = re.compile(r"-[\d,.\s]*")


def normalize_text(value: object) -> str:
    """Strip and collapse whitespace. Empty and null become an empty string."""
    if value is None:
        return ""
    return _WHITESPACE.sub(" ", str(value)).strip()


def match_key(value: object) -> str:
    return normalize_text(value).casefold()


def split_list(value: object) -> list[str]:
    """Split a comma-separated field. Null becomes an empty list."""
    if value is None:
        return []
    parts = value if isinstance(value, list) else str(value).split(",")
    result: list[str] = []
    seen: set[str] = set()
    for part in parts:
        display = normalize_text(part)
        if not display:
            continue
        token = display.casefold()
        if token in seen:
            continue
        seen.add(token)
        result.append(display)
    return result


def parse_rating(value: object) -> float | None:
    """Parse a Zomato rate. Values outside 0–5 and non-numeric markers become null."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return None
        number = float(value)
        if number < 0 or number > 5:
            return None
        return number

    text = normalize_text(value)
    if not text or text == "-" or text.upper() == "NEW":
        return None
    head = text.split("/", 1)[0].strip()
    try:
        number = float(head)
    except ValueError:
        return None
    if number < 0 or number > 5:
        return None
    return number


def parse_cost(value: object) -> int | None:
    """Parse approx cost for two. Currency marks and commas are ignored."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return None
        if value < 0:
            return None
        return int(value)

    text = normalize_text(value)
    if not text or text == "-" or _NEGATIVE_NUMBER.fullmatch(text):
        return None
    digits = _NON_DIGITS.sub("", text)
    if not digits:
        return None
    return int(digits)


def parse_votes(value: object) -> int:
    """Parse vote counts. Missing or negative values become 0."""
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return 0
        return max(int(value), 0)

    text = normalize_text(value).replace(",", "")
    if not text or text == "-":
        return 0
    try:
        return max(int(float(text)), 0)
    except ValueError:
        return 0
