"""Synthetic company generator: GL detail, trial balance, budget, chart, drivers and ground truth.

Everything here is invented. The company, vendors and customers are
placeholder names. The same author wrote this generator and the tool, so
results on this data show the tool works on data shaped the way its author
expected; they are not evidence about real ledgers.

What it builds (2024-01 to 2026-12, files cut at `as_of`):
- seasonality (retail and service profiles), trends, a January rent step
- driver-based lines: two products with units and prices (price-volume-mix),
  COGS and shipping per unit (flex), salaries per head (flex)
- one-off spikes in history (trade shows, professional fees)
- injected 2026 deviations: material shocks and deliberately small ones
- an account the mapping rules do not cover (7450), which must show up in
  the unmapped report
"""

from __future__ import annotations

import csv
import random
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from . import periods
from .config import Config, Materiality
from .money import from_float
from .variance import is_material

COMPANY = "Larkspur Sample Supply Co. (fictional)"
START, END, BUDGET_YEAR = "2024-01", "2026-12", 2026

RETAIL = [0.80, 0.74, 0.88, 0.93, 0.98, 0.97, 0.94, 0.96, 1.02, 1.12, 1.30, 1.36]
SERVICE = [1.10, 1.05, 1.15, 1.05, 0.95, 0.85, 0.80, 0.85, 1.00, 1.05, 1.05, 1.10]
MARKETING = [0.85, 0.80, 0.95, 1.00, 0.95, 0.90, 0.85, 0.90, 1.05, 1.20, 1.35, 1.20]
UTILITY = [1.35, 1.30, 1.10, 0.90, 0.80, 0.95, 1.10, 1.10, 0.90, 0.85, 1.00, 1.25]

# code, name, type, group, series type, source GL codes
CHART = [
    ("4000", "Product revenue: kettles", "revenue", "Product revenue", "driver", ["4000"]),
    ("4010", "Product revenue: mugs", "revenue", "Product revenue", "driver", ["4010"]),
    ("4100", "Service revenue", "revenue", "Services", "seasonal", ["4100"]),
    ("5000", "COGS: kettles", "cogs", "Cost of goods", "driver", ["5000"]),
    ("5010", "COGS: mugs", "cogs", "Cost of goods", "driver", ["5010"]),
    ("5100", "Shipping and fulfillment", "cogs", "Fulfillment", "driver", ["5100"]),
    ("6000", "Salaries and wages", "opex", "Payroll", "driver", ["6000"]),
    ("6010", "Payroll taxes and benefits", "opex", "Payroll", "driver", ["6010"]),
    ("6100", "Marketing and advertising", "opex", "Marketing", "seasonal", ["6100-01", "6100-02"]),
    ("6110", "Trade shows", "opex", "Marketing", "spiky", ["6110"]),
    ("6200", "Rent", "opex", "Facilities", "trend", ["6200"]),
    ("6210", "Utilities", "opex", "Facilities", "seasonal", ["6210"]),
    ("6300", "Software and subscriptions", "opex", "General and admin", "trend", ["6300"]),
    ("6310", "Professional fees", "opex", "General and admin", "spiky", ["6310"]),
    ("6320", "Office supplies", "opex", "General and admin", "flat", ["6320-OFF"]),
    ("6330", "Travel", "opex", "General and admin", "flat", ["6330"]),
    ("7000", "Interest income", "other_income", "Other", "flat", ["7000"]),
    ("7100", "Interest expense", "other_expense", "Other", "trend", ["7100"]),
]
UNMAPPED_CODE, UNMAPPED_NAME = "7450", "Software - new design tool (miscoded)"

VENDORS = {
    "4000": ["Online store batch", "Wholesale: Customer A017", "Wholesale: Customer B204"],
    "4010": ["Online store batch", "Wholesale: Customer C311"],
    "4100": ["Service plans: Customer D101", "Service plans: Customer E220", "Repairs counter"],
    "5000": ["Sample Kettle Works", "Placeholder Metals Ltd"],
    "5010": ["Example Ceramics Co"],
    "5100": ["Placeholder Freight", "Demo Parcel Service"],
    "6000": ["Payroll run"],
    "6010": ["Payroll run taxes", "Example Benefits Plan"],
    "6100": ["Sample Ads Network", "Mock Social Platform", "Pretend Print Shop"],
    "6110": ["Demo Trade Fairs", "Fictional Booth Builders"],
    "6200": ["Example Property Holdings"],
    "6210": ["Fictional Power and Light", "Sample Water Utility"],
    "6300": ["Example Cloud Tools", "Mock Accounting Software"],
    "6310": ["Mock Legal LLP", "Sample CPA Group"],
    "6320": ["Test Office Mart"],
    "6330": ["Pretend Airlines", "Placeholder Hotels"],
    "7000": ["Example Savings Bank"],
    "7100": ["Example Savings Bank"],
}

MONTHS = periods.month_range(START, END)

# Group thresholds written to the generated config and used for ground truth.
GROUP_MATERIALITY = {
    "Marketing": Materiality(Decimal("12"), Decimal("1500"), "and"),
    "Payroll": Materiality(Decimal("5"), Decimal("2000"), "and"),
}
DEFAULT_MATERIALITY = Materiality(Decimal("10"), Decimal("1000"), "and")


@dataclass
class Shock:
    account: str
    month: str
    amount: float
    vendor: str
    note: str


@dataclass
class Company:
    seed: int
    as_of: str
    expected: dict[tuple[str, str], float]  # noise-free actual, incl. shocks and structural changes
    actual: dict[tuple[str, str], Decimal]
    budget: dict[tuple[str, str], Decimal]
    units: dict[tuple[str, str], tuple[float, float]]  # (budget units, actual units)
    drivers: dict[tuple[str, str], tuple[str, float, float]]
    shocks: list[Shock]
    lines: list[dict] = field(default_factory=list)
    series_type: dict[str, str] = field(default_factory=dict)

    def truth(self, cfg: Config | None = None) -> set[tuple[str, str]]:
        """(account, month) pairs whose noise-free deviation from budget is material."""
        out = set()
        groups = {c[0]: c[3] for c in CHART}
        for (code, month), b in self.budget.items():
            if month > self.as_of or not month.startswith(str(BUDGET_YEAR)):
                continue
            rule = cfg.rule_for(groups[code]) if cfg else GROUP_MATERIALITY.get(groups[code], DEFAULT_MATERIALITY)
            exp = from_float(self.expected[(code, month)])
            if is_material(exp - b, b, rule):
                out.add((code, month))
        return out


def _season(profile: list[float], month: str, strength: float = 1.0) -> float:
    return 1 + strength * (profile[periods.split(month)[1] - 1] - 1)


def generate(seed: int = 7, as_of: str = "2026-09") -> Company:
    rng = random.Random(seed)
    expected: dict[tuple[str, str], float] = {}
    actual_f: dict[tuple[str, str], float] = {}
    budget_f: dict[tuple[str, str], float] = {}
    units: dict[tuple[str, str], tuple[float, float]] = {}
    drivers: dict[tuple[str, str], tuple[str, float, float]] = {}
    shocks: list[Shock] = []
    shock_parts: dict[tuple[str, str], list[Shock]] = {}

    def noise(sd: float) -> float:
        return 1 + rng.gauss(0, sd)

    budget_months = [m for m in MONTHS if m.startswith(str(BUDGET_YEAR))]

    # Products: units and prices
    price_b = {"4000": 48.0, "4010": 14.0}
    cost_b = {"5000": 19.0, "5010": 5.5}
    base_units = {"4000": 1400.0, "4010": 2600.0}
    unit_growth = {"4000": 0.012, "4010": 0.004}
    unit_shock = {m: 1.0 for m in MONTHS}
    for m in rng.sample(budget_months[:9], 2):
        unit_shock[m] = rng.choice([0.72, 1.3])
    price_dev = {m: 1.0 for m in MONTHS}
    promo = rng.choice(budget_months[4:9])
    price_dev[promo] = 0.85
    exp_units: dict[tuple[str, str], float] = {}
    act_units: dict[tuple[str, str], float] = {}
    for code in ("4000", "4010"):
        for t, m in enumerate(MONTHS):
            plan = base_units[code] * (1 + unit_growth[code]) ** t * _season(RETAIL, m)
            mix_tilt = 1.15 if code == "4010" and unit_shock[m] != 1.0 else 1.0
            e_units = plan * unit_shock[m] * mix_tilt
            a_units = round(e_units * noise(0.03))
            exp_units[(code, m)] = e_units
            act_units[(code, m)] = a_units
            price = price_b[code] * price_dev[m]
            expected[(code, m)] = e_units * price
            actual_f[(code, m)] = a_units * price * noise(0.005)
            if m in budget_months:
                bu = round(plan)
                budget_f[(code, m)] = bu * price_b[code]
                units[(code, m)] = (bu, a_units)
                drivers[(code, m)] = ("units", bu, a_units)
    for rev, cogs in (("4000", "5000"), ("4010", "5010")):
        for m in MONTHS:
            expected[(cogs, m)] = exp_units[(rev, m)] * cost_b[cogs]
            actual_f[(cogs, m)] = act_units[(rev, m)] * cost_b[cogs] * noise(0.01)
            if m in budget_months:
                bu = units[(rev, m)][0]
                budget_f[(cogs, m)] = bu * cost_b[cogs]
                drivers[(cogs, m)] = ("units", bu, act_units[(rev, m)])

    # Shipping: per unit, carrier rate rise mid-2026 that the budget missed
    rise = rng.choice(["2026-05", "2026-06"])
    for m in MONTHS:
        rate = 3.10 * (1.035 if m >= "2025-01" else 1.0) if m < rise else 3.10 * 1.035 * 1.12
        e_u = exp_units[("4000", m)] + exp_units[("4010", m)]
        a_u = act_units[("4000", m)] + act_units[("4010", m)]
        expected[("5100", m)] = e_u * rate
        actual_f[("5100", m)] = a_u * rate * noise(0.01)
        if m in budget_months:
            bu = units[("4000", m)][0] + units[("4010", m)][0]
            budget_f[("5100", m)] = bu * 3.10 * 1.035
            drivers[("5100", m)] = ("units shipped", bu, a_u)

    # Salaries: headcount driver, early hire and one unbudgeted hire
    early = rng.choice(["2026-02", "2026-03"])
    extra = rng.choice(["2026-07", "2026-08"])
    for m in MONTHS:
        plan_hc = 5 if m < "2025-01" else (6 if m < "2026-04" else 7)
        act_hc = plan_hc
        if m >= "2026-01":
            act_hc = 6 + (1 if m >= early else 0) + (1 if m >= extra else 0)
        rate = 4550 * (1.04 if m >= "2025-01" else 1.0) * (1.04 if m >= "2026-01" else 1.0)
        expected[("6000", m)] = act_hc * rate
        actual_f[("6000", m)] = act_hc * rate * noise(0.008)
        expected[("6010", m)] = expected[("6000", m)] * 0.19
        actual_f[("6010", m)] = actual_f[("6000", m)] * 0.19 * noise(0.01)
        if m in budget_months:
            budget_f[("6000", m)] = plan_hc * rate
            budget_f[("6010", m)] = plan_hc * rate * 0.19
            drivers[("6000", m)] = ("headcount", plan_hc, act_hc)

    # Plain series
    def series(code, base, growth, profile=None, strength=1.0, sd=0.03, step_jan=0.0):
        for t, m in enumerate(MONTHS):
            years = periods.split(m)[0] - periods.split(START)[0]
            level = base * (1 + growth) ** t * (1 + step_jan) ** years
            e = level * (_season(profile, m, strength) if profile else 1.0)
            expected[(code, m)] = e
            actual_f[(code, m)] = e * noise(sd)
            if m in budget_months:
                budget_f[(code, m)] = e

    series("4100", 16000, 0.006, SERVICE)
    series("6100", 9000, 0.005, MARKETING)
    series("6200", 7500, 0.0, step_jan=0.03, sd=0.0)
    series("6210", 1400, 0.002, UTILITY, sd=0.06)
    series("6300", 2600, 0.015)
    series("6320", 700, 0.0, sd=0.15)
    series("6330", 2200, 0.003, sd=0.2)
    series("7000", 120, 0.0, sd=0.1)
    series("7100", 950, -0.01, sd=0.02)

    # Spiky series: a base plus event months; the budget plans the usual show month
    def spiky(code, base, events, planned, jitter_shift):
        for m in MONTHS:
            e = base
            year, mon = periods.split(m)
            event = events.get(mon, 0.0)
            shifted = jitter_shift.get(year)
            if shifted:
                event = events.get(shifted[1], 0.0) if mon == shifted[0] else (0.0 if mon == shifted[1] else event)
            expected[(code, m)] = base + event
            actual_f[(code, m)] = base * noise(0.08) + event * noise(0.05)
            if m in budget_months:
                budget_f[(code, m)] = e + planned.get(mon, 0.0)

    show_shift = rng.choice([(4, 3), (10, 9)])  # 2026: one show lands a month later than planned
    spiky("6110", 1200, {3: 11000, 9: 14000}, {3: 11000, 9: 14000}, {2026: show_shift})
    spiky("6310", 2100, {2: 6500, 3: 4500}, {2: 6500, 3: 4500}, {})

    # Injected shocks in 2026 on plain lines: some material, some deliberately small
    eligible = ["4100", "6100", "6300", "6310", "6200"]
    cells = [(a, m) for a in eligible for m in budget_months]
    picks = rng.sample(cells, 9)
    for i, (code, m) in enumerate(picks):
        big = i < 5
        frac = rng.uniform(0.25, 0.5) if big else rng.uniform(0.03, 0.06)
        direction = -1 if code == "4100" and rng.random() < 0.5 else 1
        if code != "4100" and not big and rng.random() < 0.4:
            direction = -1
        amount = direction * frac * budget_f[(code, m)]
        vendor = rng.choice(VENDORS[code])
        note = "One-off: " + ("large order" if code == "4100" and direction > 0 else
                              "lost contract credit" if code == "4100" else
                              "campaign overspend" if code == "6100" else
                              "unplanned engagement" if code == "6310" else
                              "annual licence true-up" if code == "6300" else "CAM reconciliation")
        shock = Shock(code, m, amount, vendor, note)
        shocks.append(shock)
        shock_parts.setdefault((code, m), []).append(shock)
        expected[(code, m)] += amount
        actual_f[(code, m)] += amount

    company = Company(
        seed=seed, as_of=as_of, expected=expected,
        actual={k: from_float(max(v, 0.0)) for k, v in actual_f.items()},
        budget={k: from_float(v) for k, v in budget_f.items()},
        units=units, drivers=drivers, shocks=shocks,
        series_type={c[0]: c[4] for c in CHART},
    )
    company.lines = _gl_lines(company, shock_parts, rng)
    return company


def _split_cents(total: Decimal, weights: list[float]) -> list[Decimal]:
    cents = int(total * 100)
    if len(weights) <= 1 or cents < len(weights) * 100:
        return [total]
    scale = sum(weights)
    out = [int(cents * w // scale) for w in weights[:-1]]
    out.append(cents - sum(out))
    return [Decimal(c) / 100 for c in out]


def _gl_lines(company: Company, shock_parts: dict, rng: random.Random) -> list[dict]:
    chart = {c[0]: c for c in CHART}
    # Each vendor keeps a stable share of its account, so month-on-month vendor moves mean something.
    shares = {code: [rng.uniform(0.5, 1.5) for _ in VENDORS[code]] for code in chart}
    rows = []
    for m in MONTHS:
        year, mon = periods.split(m)
        for code, (_, name, kind, _, _, sources) in chart.items():
            total = company.actual[(code, m)]
            pieces: list[tuple[Decimal, str, str]] = []
            for shock in shock_parts.get((code, m), []):
                amt = from_float(abs(shock.amount))
                if shock.amount > 0 and amt < total:
                    pieces.append((amt, shock.vendor, shock.note))
                    total -= amt
            weights = [w * rng.uniform(0.92, 1.08) for w in shares[code]]
            for vendor, amt in zip(VENDORS[code], _split_cents(total, weights), strict=False):
                pieces.append((amt, vendor, f"{name} {periods.short_label(m)}"))
            for amt, vendor, desc in pieces:
                if amt == 0:
                    continue
                day = rng.randint(1, 28)
                income = kind in {"revenue", "other_income"}
                rows.append({
                    "Posting Date": f"{year:04d}-{mon:02d}-{day:02d}",
                    "Account": rng.choice(sources),
                    "Account Name": name,
                    "Description": desc,
                    "Vendor": vendor,
                    "Debit": "" if income else f"{amt:.2f}",
                    "Credit": f"{amt:.2f}" if income else "",
                })
        if m >= "2026-05":
            amt = from_float(1750 + rng.uniform(-50, 50))
            rows.append({"Posting Date": f"{year:04d}-{mon:02d}-15", "Account": UNMAPPED_CODE,
                         "Account Name": UNMAPPED_NAME, "Description": "Design tool seats",
                         "Vendor": "Mock Design Suite", "Debit": f"{amt:.2f}", "Credit": ""})
    rows.sort(key=lambda r: (r["Posting Date"], r["Account"]))
    return rows


CONFIG_TOML = """# budget-var config for the synthetic example company (fictional).
[company]
name = "{company}"
fiscal_year_start_month = 1

[input]
# GL and trial balance amounts are debit-positive (revenue shows as credits).
sign_convention = "debit_positive"
tb_mode = "ytd_balance"

# Columns are auto-detected; name them here when a header is unusual.
[columns.gl]
date = "Posting Date"

# Source codes that are not chart accounts. Exact, then longest prefix, then regex.
[[mapping]]
match = "regex"
pattern = '^6100-\\d{{2}}$'
account = "6100"

[[mapping]]
match = "prefix"
pattern = "6320-"
account = "6320"

# Balance-sheet ranges in the trial balance are dropped on purpose.
[[mapping]]
match = "prefix"
pattern = "1"
account = "@ignore"

[[mapping]]
match = "prefix"
pattern = "2"
account = "@ignore"

# Uncomment to fix the miscoded software account that the unmapped report finds:
# [[mapping]]
# match = "exact"
# pattern = "7450"
# account = "6300"

[materiality]
pct = 10
abs = 1000
mode = "and"

[materiality.groups."Marketing"]
pct = 12
abs = 1500

[materiality.groups."Payroll"]
pct = 5
abs = 2000

[forecast]
holdout = 6
season_length = 12
methods = ["naive", "run_rate", "seasonal_naive", "ses", "holt_winters"]

[commentary]
top_contributors = 2
"""


def _write(path: Path, headers: list[str], rows: list[list[object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        w.writerows(rows)


def write(company: Company, out_dir: Path) -> dict[str, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    as_of = company.as_of
    paths = {name: out_dir / f"{name}.csv" for name in ("coa", "gl", "tb", "budget", "drivers")}
    _write(paths["coa"], ["Account", "Name", "Type", "Group"], [[c[0], c[1], c[2], c[3]] for c in CHART])

    gl = [r for r in company.lines if r["Posting Date"][:7] <= as_of]
    _write(paths["gl"], list(gl[0]), [list(r.values()) for r in gl])

    # Trial balance: YTD P&L balances by source code (debit-positive) plus two balance-sheet rows
    ytd: dict[tuple[str, str], Decimal] = {}
    names: dict[str, str] = {}
    for r in gl:
        m = r["Posting Date"][:7]
        amt = Decimal(r["Debit"] or "0") - Decimal(r["Credit"] or "0")
        ytd[(r["Account"], m)] = ytd.get((r["Account"], m), Decimal(0)) + amt
        names[r["Account"]] = r["Account Name"]
    tb_rows = []
    for code in sorted(names):
        running: dict[int, Decimal] = {}
        for m in periods.month_range(START, as_of):
            year = periods.split(m)[0]
            running[year] = running.get(year, Decimal(0)) + ytd.get((code, m), Decimal(0))
            if any(k[0] == code and k[1][:4] == str(year) and k[1] <= m for k in ytd):
                tb_rows.append([code, names[code], m, f"{running[year]:.2f}"])
    for m in periods.month_range(START, as_of):
        tb_rows.append(["1000", "Operating cash", m, "50000.00"])
        tb_rows.append(["2000", "Accounts payable", m, "-18000.00"])
    _write(paths["tb"], ["Account", "Account Name", "Period", "Balance"], tb_rows)

    months = [m for m in MONTHS if m.startswith(str(BUDGET_YEAR))]
    _write(paths["budget"], ["Account", "Name"] + months,
           [[c[0], c[1]] + [f"{company.budget[(c[0], m)]:.2f}" for m in months] for c in CHART])
    _write(paths["drivers"], ["Account", "Month", "Driver", "Budget Units", "Actual Units"],
           [[code, m, name, f"{bu:.0f}", f"{au:.0f}" if m <= as_of else ""]
            for (code, m), (name, bu, au) in sorted(company.drivers.items())])
    cfg_path = out_dir / "budget-var.toml"
    cfg_path.write_text(CONFIG_TOML.format(company=COMPANY), encoding="utf-8")
    paths["config"] = cfg_path
    return paths


def full_series(company: Company, code: str) -> list[float]:
    return [float(company.actual[(code, m)]) for m in MONTHS]

