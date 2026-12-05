"""Load the chart of accounts, GL detail or trial balance, budget and drivers.

Sign handling: the tool works in *natural* amounts, where revenue and
expense are both positive in a normal month. GL exports are usually
debit-positive (expenses positive, revenue negative), so with
`sign_convention = "debit_positive"` income accounts are flipped.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from . import periods
from .config import Config, MappingRule
from .money import ZERO, parse_money
from .tables import ColumnError, read_table, resolve


class AccountType(StrEnum):
    REVENUE = "revenue"
    COGS = "cogs"
    OPEX = "opex"
    OTHER_INCOME = "other_income"
    OTHER_EXPENSE = "other_expense"


TYPE_ALIASES = {
    "revenue": AccountType.REVENUE, "income": AccountType.REVENUE, "sales": AccountType.REVENUE,
    "cogs": AccountType.COGS, "cost of sales": AccountType.COGS, "cost of goods sold": AccountType.COGS,
    "cost of revenue": AccountType.COGS,
    "opex": AccountType.OPEX, "expense": AccountType.OPEX, "operating expense": AccountType.OPEX,
    "operating expenses": AccountType.OPEX,
    "other income": AccountType.OTHER_INCOME, "other_income": AccountType.OTHER_INCOME,
    "other": AccountType.OTHER_EXPENSE, "other expense": AccountType.OTHER_EXPENSE,
    "other_expense": AccountType.OTHER_EXPENSE,
}
INCOME_TYPES = {AccountType.REVENUE, AccountType.OTHER_INCOME}
IGNORE = "@ignore"


def favorable_sign(kind: AccountType) -> int:
    """+1 when more actual than budget is good (income), -1 when it is bad (costs)."""
    return 1 if kind in INCOME_TYPES else -1


@dataclass(frozen=True)
class Account:
    code: str
    name: str
    type: AccountType
    group: str

    @property
    def sign(self) -> int:
        return favorable_sign(self.type)


def _code(value: object) -> str:
    text = str(value).strip()
    return text[:-2] if re.fullmatch(r"\d+\.0", text) else text


def load_coa(path: Path, cfg: Config) -> dict[str, Account]:
    headers, rows = read_table(path)
    cols = resolve(headers, "coa", cfg.columns.get("coa"), required=("account", "type"))
    coa: dict[str, Account] = {}
    for i, row in enumerate(rows, start=2):
        code = _code(row.get(cols["account"]) or "")
        if not code:
            continue
        raw_type = str(row.get(cols["type"]) or "").strip().lower().replace("-", " ")
        kind = TYPE_ALIASES.get(raw_type) or TYPE_ALIASES.get(raw_type.replace("_", " "))
        if kind is None:
            raise ColumnError(f"{Path(path).name} row {i}: unknown account type {raw_type!r} for {code}")
        name = str(row.get(cols["name"]) or code).strip() if cols["name"] else code
        group = str(row.get(cols["group"]) or "").strip() if cols["group"] else ""
        coa[code] = Account(code, name, kind, group or name)
    if not coa:
        raise ColumnError(f"{Path(path).name} has no accounts")
    return coa


class Mapper:
    """Map source account codes to chart-of-accounts codes.

    Order: a code that is already in the chart maps to itself; then exact
    rules; then prefix rules, longest prefix first; then regex rules in file
    order. Anything left is unmapped and reported, never guessed. A rule whose
    target is `@ignore` drops the lines on purpose (balance-sheet ranges in a
    trial balance, for example).
    """

    def __init__(self, coa: dict[str, Account], rules: list[MappingRule]):
        self.coa = coa
        for rule in rules:
            if rule.account != IGNORE and rule.account not in coa:
                raise ValueError(f"mapping rule {rule.pattern!r} targets unknown account {rule.account!r}")
        self.exact = {r.pattern: r.account for r in rules if r.match == "exact"}
        self.prefix = sorted((r for r in rules if r.match == "prefix"), key=lambda r: -len(r.pattern))
        self.regex = [(re.compile(r.pattern), r.account) for r in rules if r.match == "regex"]

    def map(self, code: str) -> tuple[str | None, str]:
        if code in self.coa:
            return code, "chart"
        if code in self.exact:
            return self.exact[code], "exact"
        for rule in self.prefix:
            if code.startswith(rule.pattern):
                return rule.account, f"prefix {rule.pattern}"
        for rx, account in self.regex:
            if rx.search(code):
                return account, f"regex {rx.pattern}"
        return None, "unmapped"


@dataclass
class GLLine:
    month: str
    date: str
    source_account: str
    source_name: str
    description: str
    vendor: str
    amount: Decimal  # as exported (debit-positive or natural, per config)
    account: str | None = None
    natural: Decimal = ZERO


@dataclass
class UnmappedAccount:
    source_account: str
    source_name: str
    lines: int
    total: Decimal
    first_month: str
    last_month: str


@dataclass
class Actuals:
    by_account: dict[tuple[str, str], Decimal]
    lines: list[GLLine]
    unmapped: list[UnmappedAccount]
    months: list[str]
    mapped_by: dict[str, str] = field(default_factory=dict)
    has_detail: bool = True


def load_gl(path: Path, cfg: Config) -> list[GLLine]:
    headers, rows = read_table(path)
    cols = resolve(headers, "gl", cfg.columns.get("gl"), required=("date", "account"))
    if not cols["amount"] and not (cols["debit"] or cols["credit"]):
        raise ColumnError(f"{Path(path).name}: need an amount column or debit/credit columns; headers {headers}")
    out = []
    for i, row in enumerate(rows, start=2):
        code = _code(row.get(cols["account"]) or "")
        if not code:
            continue
        raw_date = row.get(cols["date"])
        try:
            month = periods.parse_month(raw_date, dayfirst=cfg.dayfirst)
        except ValueError as exc:
            raise ColumnError(f"{Path(path).name} row {i}: {exc}") from exc
        if cols["amount"]:
            amount = parse_money(row.get(cols["amount"]))
        else:
            dr = parse_money(row.get(cols["debit"])) if cols["debit"] else ZERO
            cr = parse_money(row.get(cols["credit"])) if cols["credit"] else ZERO
            amount = dr - cr
        out.append(GLLine(
            month=month, date=str(raw_date).strip(), source_account=code,
            source_name=str(row.get(cols["account_name"]) or "").strip() if cols["account_name"] else "",
            description=str(row.get(cols["description"]) or "").strip() if cols["description"] else "",
            vendor=str(row.get(cols["vendor"]) or "").strip() if cols["vendor"] else "",
            amount=amount,
        ))
    return out


def load_tb(path: Path, cfg: Config) -> list[GLLine]:
    """Monthly trial balance -> one synthetic line per account and month of activity.

    `tb_mode = "ytd_balance"` means each row is a year-to-date P&L balance;
    monthly activity is the difference from the previous month in the same
    fiscal year (the first fiscal month is its own activity).
    """
    headers, rows = read_table(path)
    cols = resolve(headers, "tb", cfg.columns.get("tb"), required=("account", "month"))
    if not cols["amount"] and not (cols["debit"] or cols["credit"]):
        raise ColumnError(f"{Path(path).name}: need an amount/balance column or debit/credit columns")
    balances: dict[str, dict[str, Decimal]] = defaultdict(dict)
    names: dict[str, str] = {}
    for i, row in enumerate(rows, start=2):
        code = _code(row.get(cols["account"]) or "")
        if not code:
            continue
        try:
            month = periods.parse_month(row.get(cols["month"]), dayfirst=cfg.dayfirst)
        except ValueError as exc:
            raise ColumnError(f"{Path(path).name} row {i}: {exc}") from exc
        if cols["amount"]:
            amount = parse_money(row.get(cols["amount"]))
        else:
            amount = (parse_money(row.get(cols["debit"])) if cols["debit"] else ZERO) - (
                parse_money(row.get(cols["credit"])) if cols["credit"] else ZERO)
        balances[code][month] = balances[code].get(month, ZERO) + amount
        if cols["account_name"]:
            names[code] = str(row.get(cols["account_name"]) or "").strip()
    out = []
    for code, by_month in balances.items():
        prev_balance: dict[str, Decimal] = {}
        for month in sorted(by_month):
            value = by_month[month]
            if cfg.tb_mode == "ytd_balance":
                fy = periods.fy_start(month, cfg.fy_start_month)
                activity = value - prev_balance.get(fy, ZERO)
                prev_balance[fy] = value
            else:
                activity = value
            out.append(GLLine(month, month, code, names.get(code, ""), "trial balance", "", activity))
    return out


def build_actuals(lines: list[GLLine], coa: dict[str, Account], cfg: Config, has_detail: bool = True) -> Actuals:
    mapper = Mapper(coa, cfg.rules)
    by_account: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    mapped: list[GLLine] = []
    unmapped: dict[str, list[GLLine]] = defaultdict(list)
    mapped_by: dict[str, str] = {}
    for line in lines:
        account, how = mapper.map(line.source_account)
        if account == IGNORE:
            continue
        if account is None:
            unmapped[line.source_account].append(line)
            continue
        mapped_by[line.source_account] = f"{account} ({how})"
        flip = cfg.sign_convention == "debit_positive" and coa[account].type in INCOME_TYPES
        line.account = account
        line.natural = -line.amount if flip else line.amount
        by_account[(account, line.month)] += line.natural
        mapped.append(line)
    report = [
        UnmappedAccount(
            source_account=code,
            source_name=next((ln.source_name for ln in group if ln.source_name), ""),
            lines=len(group),
            total=sum((ln.amount for ln in group), ZERO),
            first_month=min(ln.month for ln in group),
            last_month=max(ln.month for ln in group),
        )
        for code, group in unmapped.items()
    ]
    report.sort(key=lambda u: -abs(u.total))
    months = sorted({ln.month for ln in lines})
    return Actuals(dict(by_account), mapped, report, months, mapped_by, has_detail)


def load_budget(path: Path, cfg: Config, coa: dict[str, Account]) -> tuple[dict[tuple[str, str], Decimal], list[str]]:
    """Budget in long (account, month, amount) or wide (account + one column per month) layout.

    Budgets are read as natural amounts (revenue and costs both positive).
    Returns the budget and a list of warnings for rows that map to no account.
    """
    headers, rows = read_table(path)
    overrides = cfg.columns.get("budget")
    cols = resolve(headers, "budget", overrides, required=("account",))
    mapper = Mapper(coa, cfg.rules)
    budget: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    warnings: list[str] = []
    skipped: dict[str, Decimal] = defaultdict(lambda: ZERO)

    long_layout = bool(cols["month"] and cols["amount"])
    month_cols: list[tuple[str, str]] = []
    if not long_layout:
        for h in headers:
            if h == cols["account"]:
                continue
            try:
                month_cols.append((h, periods.parse_month(h, cfg.budget_year)))
            except ValueError:
                continue
        if not month_cols:
            raise ColumnError(
                f"{Path(path).name}: budget needs account+month+amount columns or one column per month "
                "(bare month names need [input] budget_year)."
            )

    for row in rows:
        code = _code(row.get(cols["account"]) or "")
        if not code:
            continue
        account, _ = mapper.map(code)
        if account == IGNORE:
            continue
        cells = ([(periods.parse_month(row.get(cols["month"]), cfg.budget_year, cfg.dayfirst),
                   row.get(cols["amount"]))] if long_layout
                 else [(month, row.get(h)) for h, month in month_cols])
        for month, raw in cells:
            amount = parse_money(raw)
            if account is None:
                skipped[code] += amount
            else:
                budget[(account, month)] += amount
    for code, total in sorted(skipped.items()):
        warnings.append(f"budget account {code} is not in the chart of accounts or mapping rules ({total} skipped)")
    return dict(budget), warnings


@dataclass(frozen=True)
class DriverRow:
    driver: str
    budget_units: Decimal
    actual_units: Decimal


def load_drivers(path: Path, cfg: Config, coa: dict[str, Account]) -> dict[tuple[str, str], DriverRow]:
    headers, rows = read_table(path)
    cols = resolve(headers, "drivers", cfg.columns.get("drivers"),
                   required=("account", "month", "budget_units", "actual_units"))
    mapper = Mapper(coa, cfg.rules)
    out: dict[tuple[str, str], DriverRow] = {}
    for i, row in enumerate(rows, start=2):
        code = _code(row.get(cols["account"]) or "")
        if not code:
            continue
        account, _ = mapper.map(code)
        if account is None or account == IGNORE:
            raise ColumnError(f"{Path(path).name} row {i}: driver account {code!r} is not in the chart")
        month = periods.parse_month(row.get(cols["month"]), cfg.budget_year, cfg.dayfirst)
        name = str(row.get(cols["driver"]) or "units").strip() if cols["driver"] else "units"
        out[(account, month)] = DriverRow(name, parse_money(row.get(cols["budget_units"])),
                                          parse_money(row.get(cols["actual_units"])))
    return out
