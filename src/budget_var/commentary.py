"""Rule-based commentary drafts for material variances. No language model; every
number in a sentence comes from the variance pack. They are drafts to edit."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from . import periods
from .ledger import INCOME_TYPES, Account, Actuals
from .money import ZERO, fmt_money, q
from .variance import FlexRow, PLLine, PVMRow, VarianceResult

DRAFT = "DRAFT"


@dataclass
class Comment:
    key: str
    label: str
    scope: str
    status: str
    variance: Decimal
    text: str


def _vendor_moves(actuals: Actuals, accounts: set[str], month: str) -> list[tuple[str, Decimal, Decimal, int]]:
    """Per vendor: (vendor, this month, trailing 3-month average, line count this month)."""
    prior = {periods.add_months(month, -k) for k in (1, 2, 3)}
    now: dict[str, Decimal] = defaultdict(lambda: ZERO)
    count: dict[str, int] = defaultdict(int)
    before: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for line in actuals.lines:
        if line.account not in accounts:
            continue
        vendor = line.vendor or line.description or "(no vendor)"
        if line.month == month:
            now[vendor] += line.natural
            count[vendor] += 1
        elif line.month in prior:
            before[vendor] += line.natural
    vendors = set(now) | set(before)
    return [(v, now[v], q(before[v] / 3), count[v]) for v in vendors]


def _drivers_text(actuals: Actuals, accounts: set[str], month: str, direction: int, top_n: int) -> str:
    """direction = sign of the raw variance (actual - budget)."""
    if not actuals.has_detail:
        return "no GL detail was loaded (trial balance input), so no line-level drivers are shown"
    moves = _vendor_moves(actuals, accounts, month)
    if not moves:
        return "no GL lines were posted this month"
    ranked = sorted(moves, key=lambda r: -(r[1] - r[2]) * direction)
    picks = [r for r in ranked if (r[1] - r[2]) * direction > 0][:top_n]
    if not picks:
        picks = sorted(moves, key=lambda r: -abs(r[1]))[:top_n]
        return "largest lines this month: " + "; ".join(f"{v} {fmt_money(n)}" for v, n, _, _ in picks)
    parts = []
    for vendor, now, avg, lines in picks:
        entries = f"{lines} entr{'y' if lines == 1 else 'ies'}"
        parts.append(f"{vendor} ({fmt_money(now)} across {entries} vs a {fmt_money(avg)} three-month average)")
    return "driven by " + " and ".join(parts)


def _accounts_text(result: VarianceResult, group: PLLine, direction: int, top_n: int) -> str:
    members = [ln for ln in result.lines if ln.level == "account" and ln.key in group.accounts]
    ranked = sorted(members, key=lambda ln: -ln.scopes["month"].variance * direction)
    picks = [ln for ln in ranked if ln.scopes["month"].variance * direction > 0][:top_n]
    if not picks:
        return "no single account in the group moved in the same direction"
    return "driven by " + " and ".join(
        f"{ln.label.split(' ', 1)[-1]} ({fmt_money(ln.scopes['month'].variance)})" for ln in picks)


def _flex_text(row: FlexRow) -> str:
    return (f"{row.driver}: {row.actual_units:,.0f} actual vs {row.budget_units:,.0f} budgeted; "
            f"volume effect {fmt_money(row.volume_effect)}, {row.effect_name} effect {fmt_money(row.rate_effect)}")


def _pvm_text(row: PVMRow) -> str:
    return (f"price {fmt_money(row.price_effect)}, volume {fmt_money(row.volume_effect)}, "
            f"mix {fmt_money(row.mix_effect)}")


def _direction_words(line: PLLine, income: bool) -> str:
    over = line.scopes["month"].variance > 0
    if income:
        return "above" if over else "below"
    return "over" if over else "under"


def draft(result: VarianceResult, actuals: Actuals, coa: dict[str, Account], top_n: int = 2) -> list[Comment]:
    month = result.as_of
    flex = {(r.account, r.scope): r for r in result.flex}
    pvm = {(r.group, r.scope): r for r in result.pvm}
    out = []
    for line in result.lines:
        if line.level not in {"account", "group"}:
            continue
        cmp_ = line.scopes["month"]
        if not cmp_.material:
            continue
        income = line.sign > 0 and any(coa[a].type in INCOME_TYPES for a in line.accounts)
        name = line.label.split(" ", 1)[1] if line.level == "account" and " " in line.label else line.label
        pct = f" ({abs(cmp_.pct)}%)" if cmp_.pct is not None else " (no budget)"
        text = (f"{DRAFT}: {name} was {fmt_money(abs(cmp_.variance))}{pct} {_direction_words(line, income)} "
                f"budget in {periods.label(month)}, {cmp_.status}. ")
        direction = 1 if cmp_.variance > 0 else -1
        if line.level == "group":
            detail = _accounts_text(result, line, direction, top_n)
        else:
            detail = _drivers_text(actuals, set(line.accounts), month, direction, top_n)
        text += detail[0].upper() + detail[1:] + "."
        if line.level == "account" and (line.key, "month") in flex:
            text += f" Flex split, {_flex_text(flex[(line.key, 'month')])}."
        if line.level == "group" and (line.group, "month") in pvm:
            text += f" Price-volume-mix: {_pvm_text(pvm[(line.group, 'month')])}."
        ytd = line.scopes["ytd"]
        ytd_word = ytd.status if ytd.variance else "on budget"
        text += f" Year to date the line is {fmt_money(abs(ytd.variance))} {ytd_word}."
        out.append(Comment(line.key, line.label, "month", cmp_.status, cmp_.variance, text))
    return out
