"""Money helpers. Every amount the tool reports is a Decimal rounded to cents.

Rounding rule: ROUND_HALF_UP to 0.01. Floats appear only inside the forecasting
math; `from_float` converts them back through `repr` (the shortest string that
round-trips the float) and then rounds half-up to cents.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")
TENTH = Decimal("0.1")
ZERO = Decimal("0")
HUNDRED = Decimal("100")

_STRIP = re.compile(r"[^0-9.+\-eE]")


def q(value: Decimal) -> Decimal:
    """Round to cents, half-up."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def parse_money(value: object) -> Decimal:
    """Parse a cell into a Decimal.

    Handles currency symbols, thousands separators, accounting parentheses
    `(1,234.50)` and a trailing minus `1234.50-`. Blank cells are zero.
    """
    if value is None:
        return ZERO
    if isinstance(value, bool):
        raise ValueError(f"not a money amount: {value!r}")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(repr(value))
    text = str(value).strip()
    if text in {"", "-", "--"}:
        return ZERO
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1]
    if text.endswith("-") and len(text) > 1:
        negative, text = True, text[:-1]
    cleaned = _STRIP.sub("", text)
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"not a money amount: {value!r}") from exc
    if not amount.is_finite():
        raise ValueError(f"not a money amount: {value!r}")
    return -amount if negative else amount


def from_float(value: float) -> Decimal:
    """Convert a forecasting float back to money (repr, then half-up to cents)."""
    return q(Decimal(repr(float(value))))


def pct_of(part: Decimal, base: Decimal) -> Decimal | None:
    """`part` as a percent of |base|, one decimal place. None when base is zero."""
    if base == 0:
        return None
    return (part / abs(base) * HUNDRED).quantize(TENTH, rounding=ROUND_HALF_UP)


def fmt_money(value: Decimal, cents: bool = False) -> str:
    """`$4,200` (or `$4,200.00`). Negative values get a leading minus."""
    amount = q(value) if cents else value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    sign = "-" if amount < 0 else ""
    body = f"{abs(amount):,.2f}" if cents else f"{abs(amount):,.0f}"
    return f"{sign}${body}"
