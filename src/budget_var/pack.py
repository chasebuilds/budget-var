"""Glue: load inputs, run the variance engine, forecasts and commentary into one Pack."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from . import periods
from .commentary import Comment, draft
from .config import Config
from .forecast import SeriesForecast, forecast_series
from .ledger import Account, Actuals, build_actuals, load_budget, load_coa, load_drivers, load_gl, load_tb
from .money import ZERO, from_float
from .variance import PLLine, VarianceResult, compute


@dataclass
class Outlook:
    key: str
    label: str
    level: str
    sign: int
    ytd_actual: Decimal
    forecast_rest: Decimal
    fy_outlook: Decimal
    fy_budget: Decimal
    lower_rest: Decimal | None = None
    upper_rest: Decimal | None = None

    @property
    def variance(self) -> Decimal:
        return self.fy_outlook - self.fy_budget

    @property
    def favorable_variance(self) -> Decimal:
        return self.variance * self.sign


@dataclass
class Pack:
    company: str
    as_of: str
    cfg: Config
    coa: dict[str, Account]
    actuals: Actuals
    budget: dict[tuple[str, str], Decimal]
    result: VarianceResult
    comments: list[Comment]
    forecasts: dict[str, SeriesForecast]
    outlook: list[Outlook]
    future_months: list[str]
    warnings: list[str] = field(default_factory=list)
    inputs: dict[str, str] = field(default_factory=dict)

    @property
    def lines(self) -> list[PLLine]:
        return self.result.lines


def _series(actuals: Actuals, code: str, months: list[str]) -> list[float]:
    return [float(actuals.by_account.get((code, m), ZERO)) for m in months]


def build(*, coa_path: Path, budget_path: Path, gl_path: Path | None = None, tb_path: Path | None = None,
          drivers_path: Path | None = None, cfg: Config | None = None, as_of: str | None = None) -> Pack:
    cfg = cfg or Config()
    if (gl_path is None) == (tb_path is None):
        raise ValueError("give exactly one of a GL detail file or a trial balance file")
    coa = load_coa(coa_path, cfg)
    if gl_path is not None:
        raw = load_gl(gl_path, cfg)
        actuals = build_actuals(raw, coa, cfg, has_detail=True)
        source = gl_path
    else:
        raw = load_tb(tb_path, cfg)
        actuals = build_actuals(raw, coa, cfg, has_detail=False)
        source = tb_path
    budget, warnings = load_budget(budget_path, cfg, coa)
    drivers = load_drivers(drivers_path, cfg, coa) if drivers_path else {}
    if not actuals.months:
        raise ValueError("no actuals found")
    as_of = periods.parse_month(as_of) if as_of else actuals.months[-1]
    result = compute(actuals.by_account, budget, coa, cfg, as_of, drivers)
    warnings += result.notes
    if actuals.unmapped:
        total = sum((u.total for u in actuals.unmapped), ZERO)
        warnings.append(f"{len(actuals.unmapped)} unmapped GL account(s), {total} excluded from the P&L; "
                        "see the unmapped accounts report")
    comments = draft(result, actuals, coa, cfg.commentary_top_n)

    history = periods.month_range(actuals.months[0], as_of)
    fy = periods.fy_months(as_of, cfg.fy_start_month)
    future = [m for m in fy if m > as_of]
    ytd = result.scope_months["ytd"]
    forecasts: dict[str, SeriesForecast] = {}
    outlook: list[Outlook] = []
    acc_rest: dict[str, tuple[Decimal, float]] = {}
    for line in result.lines:
        if line.level != "account":
            continue
        fc = forecast_series(line.key, history, _series(actuals, line.key, history), future,
                             cfg.methods, cfg.holdout, cfg.season_length)
        forecasts[line.key] = fc
        rest = sum((from_float(p) for p in fc.point), ZERO)
        # variance of the summed horizon under the random-walk error assumption: rmse^2 * sum(k)
        var_rest = fc.rmse ** 2 * sum(range(1, len(future) + 1))
        acc_rest[line.key] = (rest, var_rest)

    coa_sign = {code: acc.sign for code, acc in coa.items()}
    for line in result.lines:
        signs = ([(c, coa_sign[c]) for c in line.accounts] if line.level == "subtotal"
                 else [(c, 1) for c in line.accounts])
        ytd_actual = sum((s * actuals.by_account.get((c, m), ZERO) for c, s in signs for m in ytd), ZERO)
        fy_budget = sum((s * budget.get((c, m), ZERO) for c, s in signs for m in fy), ZERO)
        rest = sum((s * acc_rest[c][0] for c, s in signs if c in acc_rest), ZERO)
        spread = from_float(1.2816 * math.sqrt(sum(acc_rest[c][1] for c, _ in signs if c in acc_rest)))
        outlook.append(Outlook(line.key, line.label, line.level, line.sign, ytd_actual, rest, ytd_actual + rest,
                               fy_budget, rest - spread if future else None, rest + spread if future else None))

    inputs = {"actuals": Path(source).name, "budget": Path(budget_path).name, "coa": Path(coa_path).name}
    if drivers_path:
        inputs["drivers"] = Path(drivers_path).name
    return Pack(cfg.company, as_of, cfg, coa, actuals, budget, result, comments, forecasts, outlook, future,
                warnings, inputs)
