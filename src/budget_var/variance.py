"""Variance engine: month, quarter-to-date and year-to-date, with flex and price-volume-mix splits.

Conventions
- variance = actual - budget, in natural amounts (revenue and costs positive).
- favorable variance = variance * sign, where sign is +1 for revenue and
  other income and -1 for COGS, opex and other expense. Positive is good.
- Subtotals (gross profit, operating income, net income) are income-like (+1).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from . import periods
from .config import Config, Materiality
from .ledger import Account, AccountType, DriverRow
from .money import ZERO, pct_of, q

SCOPES = ("month", "qtd", "ytd")
SCOPE_LABELS = {"month": "Month", "qtd": "Quarter to date", "ytd": "Year to date"}

SECTIONS = [
    (AccountType.REVENUE, "Revenue"),
    (AccountType.COGS, "Cost of goods sold"),
    ("gross_profit", "Gross profit"),
    (AccountType.OPEX, "Operating expenses"),
    ("operating_income", "Operating income"),
    (AccountType.OTHER_INCOME, "Other income"),
    (AccountType.OTHER_EXPENSE, "Other expense"),
    ("net_income", "Net income"),
]


def is_material(variance: Decimal, budget: Decimal, rule: Materiality) -> bool:
    """Percent AND absolute test (or either, with mode "or").

    With a zero budget the percent is undefined; any nonzero variance passes
    the percent test, so the absolute threshold decides.
    """
    abs_hit = abs(variance) >= rule.abs
    pct = pct_of(variance, budget)
    pct_hit = variance != 0 if pct is None else abs(pct) >= rule.pct
    hit = (abs_hit and pct_hit) if rule.mode == "and" else (abs_hit or pct_hit)
    return hit and variance != 0


@dataclass(frozen=True)
class Comparison:
    actual: Decimal
    budget: Decimal
    sign: int
    material: bool

    @property
    def variance(self) -> Decimal:
        return self.actual - self.budget

    @property
    def favorable_variance(self) -> Decimal:
        return self.variance * self.sign

    @property
    def pct(self) -> Decimal | None:
        return pct_of(self.variance, self.budget)

    @property
    def status(self) -> str:
        fv = self.favorable_variance
        return "flat" if fv == 0 else ("favorable" if fv > 0 else "unfavorable")


def compare(actual: Decimal, budget: Decimal, sign: int, rule: Materiality) -> Comparison:
    return Comparison(actual, budget, sign, is_material(actual - budget, budget, rule))


@dataclass
class PLLine:
    key: str
    label: str
    level: str  # account | group | section | subtotal
    section: str
    group: str
    sign: int
    rule: Materiality
    scopes: dict[str, Comparison]
    accounts: list[str] = field(default_factory=list)


@dataclass
class FlexRow:
    account: str
    label: str
    scope: str
    driver: str
    budget_units: Decimal
    actual_units: Decimal
    budget: Decimal
    flexed_budget: Decimal
    actual: Decimal
    volume_effect: Decimal
    rate_effect: Decimal
    sign: int
    effect_name: str  # "price" for revenue, "rate" for costs


@dataclass
class PVMRow:
    group: str
    scope: str
    budget: Decimal
    actual: Decimal
    volume_effect: Decimal
    mix_effect: Decimal
    price_effect: Decimal
    products: list[str]
    budget_units: Decimal
    actual_units: Decimal


@dataclass
class VarianceResult:
    as_of: str
    scope_months: dict[str, list[str]]
    lines: list[PLLine]
    flex: list[FlexRow]
    pvm: list[PVMRow]
    notes: list[str]

    def line(self, key: str) -> PLLine:
        return next(ln for ln in self.lines if ln.key == key)


def flex_split(budget: Decimal, actual: Decimal, budget_units: Decimal,
               actual_units: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """Split one month's variance into volume and rate effects.

    flexed budget = budget rate x actual units = budget x actual_units / budget_units
    volume effect = flexed budget - budget        (rounded to cents)
    rate effect   = actual - flexed budget        (takes the cent residual so the parts add up)
    With zero budget units there is no budget rate: the flexed budget equals the budget.
    Returns (flexed_budget_unrounded, volume, rate).
    """
    flexed = budget if budget_units == 0 else budget * actual_units / budget_units
    volume = q(flexed - budget)
    return flexed, volume, (actual - budget) - volume


def pvm_split(products: list[tuple[Decimal, Decimal, Decimal, Decimal]]) -> tuple[Decimal, Decimal, Decimal]:
    """Price-volume-mix for a group of revenue lines.

    Each product is (budget amount B_i, actual amount A_i, budget units Ub_i, actual units Ua_i).
    P_b,i = B_i / Ub_i, Pbar_b = sum B / sum Ub, U_a = sum Ua, U_b = sum Ub.
      volume = (U_a - U_b) * Pbar_b
      mix    = sum_i (Ua_i - Ub_i * U_a / U_b) * P_b,i      (= sum (m_a,i - m_b,i) * U_a * P_b,i)
      price  = total variance - volume - mix                (= sum (P_a,i - P_b,i) * Ua_i, plus the cent residual)
    Volume and mix are rounded to cents. Every Ub_i must be positive.
    """
    b_tot = sum((p[0] for p in products), ZERO)
    a_tot = sum((p[1] for p in products), ZERO)
    ub_tot = sum((p[2] for p in products), ZERO)
    ua_tot = sum((p[3] for p in products), ZERO)
    if ub_tot <= 0 or any(p[2] <= 0 for p in products):
        raise ValueError("price-volume-mix needs positive budget units for every product")
    volume = q((ua_tot - ub_tot) * b_tot / ub_tot)
    mix = q(sum(((ua - ub * ua_tot / ub_tot) * (b / ub) for b, _, ub, ua in products), ZERO))
    return volume, mix, (a_tot - b_tot) - volume - mix


def _sum(store: dict[tuple[str, str], Decimal], accounts: list[str], months: list[str]) -> Decimal:
    return sum((store.get((a, m), ZERO) for a in accounts for m in months), ZERO)


def compute(actuals: dict[tuple[str, str], Decimal], budget: dict[tuple[str, str], Decimal],
            coa: dict[str, Account], cfg: Config, as_of: str,
            drivers: dict[tuple[str, str], DriverRow] | None = None) -> VarianceResult:
    scope_months = {
        "month": [as_of],
        "qtd": periods.qtd_months(as_of, cfg.fy_start_month),
        "ytd": periods.ytd_months(as_of, cfg.fy_start_month),
    }
    fy = periods.fy_months(as_of, cfg.fy_start_month)
    lines: list[PLLine] = []
    notes: list[str] = []

    def make(key, label, level, section, group, sign, rule, accounts, signs=None):
        scopes = {}
        for scope, months in scope_months.items():
            if signs is None:
                a, b = _sum(actuals, accounts, months), _sum(budget, accounts, months)
            else:  # subtotal: income accounts add, cost accounts subtract
                a = sum((s * _sum(actuals, [acc], months) for acc, s in signs), ZERO)
                b = sum((s * _sum(budget, [acc], months) for acc, s in signs), ZERO)
            scopes[scope] = compare(a, b, sign, rule)
        return PLLine(key, label, level, section, group, sign, rule, scopes, list(accounts))

    def active(code: str) -> bool:
        return any(actuals.get((code, m)) or budget.get((code, m)) for m in fy)

    by_type: dict[AccountType, list[Account]] = defaultdict(list)
    for acc in sorted(coa.values(), key=lambda a: a.code):
        if active(acc.code):
            by_type[acc.type].append(acc)

    section_accounts: dict[str, list[str]] = {}
    for kind, title in SECTIONS:
        if isinstance(kind, AccountType):
            accs = by_type.get(kind, [])
            section_accounts[kind.value] = [a.code for a in accs]
            if not accs:
                continue
            groups: dict[str, list[Account]] = defaultdict(list)
            for acc in accs:
                groups[acc.group].append(acc)
            for group, members in sorted(groups.items(), key=lambda kv: kv[1][0].code):
                rule = cfg.rule_for(group)
                for acc in members:
                    lines.append(make(acc.code, f"{acc.code} {acc.name}", "account", kind.value, group, acc.sign,
                                      rule, [acc.code]))
                if len(members) > 1:
                    lines.append(make(f"group:{group}", group, "group", kind.value, group, members[0].sign, rule,
                                      [a.code for a in members]))
            lines.append(make(f"section:{kind.value}", f"Total {title.lower()}", "section", kind.value, "",
                              accs[0].sign, cfg.materiality, [a.code for a in accs]))
        else:
            include = {
                "gross_profit": [AccountType.REVENUE, AccountType.COGS],
                "operating_income": [AccountType.REVENUE, AccountType.COGS, AccountType.OPEX],
                "net_income": list(AccountType),
            }[kind]
            signs = [(code, coa[code].sign) for t in include for code in section_accounts.get(t.value, [])]
            lines.append(make(kind, title, "subtotal", kind, "", 1, cfg.materiality, [c for c, _ in signs], signs))

    flex: list[FlexRow] = []
    pvm: list[PVMRow] = []
    drivers = drivers or {}
    driver_accounts = sorted({a for a, _ in drivers} & set(coa))
    for code in driver_accounts:
        acc = coa[code]
        for scope, months in scope_months.items():
            rows = [(m, drivers.get((code, m))) for m in months]
            if not any(r for _, r in rows):
                continue
            flexed_total, ub, ua = ZERO, ZERO, ZERO
            for m, drv in rows:
                b, a = budget.get((code, m), ZERO), actuals.get((code, m), ZERO)
                if drv is None:
                    flexed_total += b
                    continue
                flexed, _, _ = flex_split(b, a, drv.budget_units, drv.actual_units)
                flexed_total += flexed
                ub += drv.budget_units
                ua += drv.actual_units
            b_sum, a_sum = _sum(budget, [code], months), _sum(actuals, [code], months)
            volume = q(flexed_total - b_sum)
            driver_name = next(r.driver for _, r in rows if r)
            flex.append(FlexRow(code, f"{acc.code} {acc.name}", scope, driver_name, ub, ua, b_sum, q(flexed_total),
                                a_sum, volume, (a_sum - b_sum) - volume, acc.sign,
                                "price" if acc.type in (AccountType.REVENUE, AccountType.OTHER_INCOME) else "rate"))

    rev_groups: dict[str, list[str]] = defaultdict(list)
    for code in driver_accounts:
        if coa[code].type == AccountType.REVENUE:
            rev_groups[coa[code].group].append(code)
    for group, codes in rev_groups.items():
        if len(codes) < 2:
            continue
        for scope, months in scope_months.items():
            products = []
            for code in codes:
                ub = sum((drivers[(code, m)].budget_units for m in months if (code, m) in drivers), ZERO)
                ua = sum((drivers[(code, m)].actual_units for m in months if (code, m) in drivers), ZERO)
                products.append((_sum(budget, [code], months), _sum(actuals, [code], months), ub, ua))
            try:
                volume, mix, price = pvm_split(products)
            except ValueError as exc:
                notes.append(f"price-volume-mix skipped for {group} ({scope}): {exc}")
                continue
            pvm.append(PVMRow(group, scope, sum((p[0] for p in products), ZERO), sum((p[1] for p in products), ZERO),
                              volume, mix, price, codes, sum((p[2] for p in products), ZERO),
                              sum((p[3] for p in products), ZERO)))
    return VarianceResult(as_of, scope_months, lines, flex, pvm, notes)
