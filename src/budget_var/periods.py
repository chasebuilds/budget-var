"""Months are plain `YYYY-MM` strings; these helpers parse and walk them."""

from __future__ import annotations

import datetime as dt
import re

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August",
               "September", "October", "November", "December"]

_ISO = re.compile(r"^(\d{4})[-/.](\d{1,2})(?:[-/.](\d{1,2}))?(?:[ T].*)?$")
_SLASH = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})$")
_MY = re.compile(r"^(\d{1,2})[-/](\d{4})$")
_COMPACT = re.compile(r"^(\d{4})(\d{2})(\d{2})?$")
_NAMED = re.compile(r"^([A-Za-z]{3,9})\.?[\s\-'/]*(\d{2}|\d{4})?$")
_NAMED_REV = re.compile(r"^(\d{4})[\s\-/]+([A-Za-z]{3,9})$")


def _ym(year: int, month: int) -> str:
    if not 1 <= month <= 12:
        raise ValueError(f"month out of range: {month}")
    return f"{year:04d}-{month:02d}"


def _month_from_name(name: str) -> int | None:
    key = name[:3].lower()
    return MONTHS.index(key) + 1 if key in MONTHS else None


def parse_month(value: object, default_year: int | None = None, dayfirst: bool = False) -> str:
    """Turn a date or period cell into `YYYY-MM`.

    Accepts dates, `2026-03`, `2026-03-15`, `03/15/2026` (or day-first with
    `dayfirst=True`), `3/2026`, `202603`, `Mar 2026`, `Mar-26`, and a bare
    `Mar` when `default_year` is given.
    """
    if isinstance(value, dt.datetime | dt.date):
        return _ym(value.year, value.month)
    text = str(value).strip()
    if not text:
        raise ValueError("empty period")
    if m := _ISO.match(text):
        return _ym(int(m[1]), int(m[2]))
    if m := _SLASH.match(text):
        a, b, year = int(m[1]), int(m[2]), int(m[3])
        year = year + 2000 if year < 100 else year
        return _ym(year, b if dayfirst else a)
    if m := _MY.match(text):
        return _ym(int(m[2]), int(m[1]))
    if m := _COMPACT.match(text):
        return _ym(int(m[1]), int(m[2]))
    if m := _NAMED_REV.match(text):
        month = _month_from_name(m[2])
        if month:
            return _ym(int(m[1]), month)
    if m := _NAMED.match(text):
        month = _month_from_name(m[1])
        if month:
            if m[2]:
                year = int(m[2])
                return _ym(year + 2000 if year < 100 else year, month)
            if default_year is not None:
                return _ym(default_year, month)
    raise ValueError(f"cannot read a month from {value!r}")


def is_month_header(value: object, default_year: int | None = None) -> bool:
    try:
        parse_month(value, default_year)
    except ValueError:
        return False
    return True


def split(month: str) -> tuple[int, int]:
    year, mon = month.split("-")
    return int(year), int(mon)


def add_months(month: str, k: int) -> str:
    year, mon = split(month)
    idx = year * 12 + (mon - 1) + k
    return _ym(idx // 12, idx % 12 + 1)


def months_between(start: str, end: str) -> int:
    (y1, m1), (y2, m2) = split(start), split(end)
    return (y2 - y1) * 12 + (m2 - m1)


def month_range(start: str, end: str) -> list[str]:
    """Inclusive list of months from start to end."""
    return [add_months(start, i) for i in range(months_between(start, end) + 1)]


def fy_start(month: str, fy_start_month: int = 1) -> str:
    year, mon = split(month)
    return _ym(year if mon >= fy_start_month else year - 1, fy_start_month)


def fy_months(month: str, fy_start_month: int = 1) -> list[str]:
    start = fy_start(month, fy_start_month)
    return [add_months(start, i) for i in range(12)]


def ytd_months(month: str, fy_start_month: int = 1) -> list[str]:
    return month_range(fy_start(month, fy_start_month), month)


def qtd_months(month: str, fy_start_month: int = 1) -> list[str]:
    start = fy_start(month, fy_start_month)
    offset = months_between(start, month)
    return month_range(add_months(start, offset // 3 * 3), month)


def fiscal_quarter(month: str, fy_start_month: int = 1) -> int:
    return months_between(fy_start(month, fy_start_month), month) // 3 + 1


def label(month: str) -> str:
    year, mon = split(month)
    return f"{MONTH_NAMES[mon - 1]} {year}"


def short_label(month: str) -> str:
    year, mon = split(month)
    return f"{MONTH_NAMES[mon - 1][:3]} {str(year)[2:]}"
