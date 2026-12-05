"""Tabular views of a Pack, plus CSV and JSON writers.

CSV cells that start with = + - @ tab or carriage return are prefixed with a
single quote unless they are plain numbers, so spreadsheet apps do not run
them as formulas (CSV/formula injection).
"""

from __future__ import annotations

import csv
import json
import re
from decimal import Decimal
from pathlib import Path

from . import periods
from .money import from_float
from .pack import Pack
from .variance import SCOPES

_NUMBER = re.compile(r"^[+-]?\d+(\.\d+)?$")
_DANGER = ("=", "+", "-", "@", "\t", "\r")


def guard(value: object) -> object:
    if isinstance(value, str) and value.startswith(_DANGER) and not _NUMBER.match(value):
        return "'" + value
    return value


def pl_rows(pack: Pack) -> list[dict]:
    rows = []
    for line in pack.lines:
        row = {"key": line.key, "line": line.label, "level": line.level, "section": line.section,
               "group": line.group, "favorable_when": "higher" if line.sign > 0 else "lower",
               "materiality_pct": line.rule.pct, "materiality_abs": line.rule.abs, "materiality_mode": line.rule.mode}
        for scope in SCOPES:
            c = line.scopes[scope]
            row |= {f"{scope}_actual": c.actual, f"{scope}_budget": c.budget, f"{scope}_variance": c.variance,
                    f"{scope}_variance_pct": c.pct, f"{scope}_status": c.status, f"{scope}_material": c.material}
        rows.append(row)
    return rows


def material_rows(pack: Pack) -> list[dict]:
    out = []
    for line in pack.lines:
        for scope in SCOPES:
            c = line.scopes[scope]
            if c.material:
                out.append({"scope": scope, "key": line.key, "line": line.label, "level": line.level,
                            "actual": c.actual, "budget": c.budget, "variance": c.variance,
                            "variance_pct": c.pct, "status": c.status})
    return out


def flex_rows(pack: Pack) -> list[dict]:
    return [{"scope": r.scope, "account": r.account, "line": r.label, "driver": r.driver,
             "budget_units": r.budget_units, "actual_units": r.actual_units, "budget": r.budget,
             "flexed_budget": r.flexed_budget, "actual": r.actual, "volume_effect": r.volume_effect,
             "price_or_rate_effect": r.rate_effect, "effect_name": r.effect_name}
            for r in pack.result.flex]


def pvm_rows(pack: Pack) -> list[dict]:
    return [{"scope": r.scope, "group": r.group, "products": " ".join(r.products), "budget": r.budget,
             "actual": r.actual, "budget_units": r.budget_units, "actual_units": r.actual_units,
             "volume_effect": r.volume_effect, "mix_effect": r.mix_effect, "price_effect": r.price_effect}
            for r in pack.result.pvm]


def comment_rows(pack: Pack) -> list[dict]:
    return [{"key": c.key, "line": c.label, "scope": c.scope, "status": c.status, "variance": c.variance,
             "draft": c.text} for c in pack.comments]


def backtest_rows(pack: Pack) -> list[dict]:
    rows = []
    for key, fc in pack.forecasts.items():
        bt = fc.backtest
        row = {"account": key, "line": pack.result.line(key).label, "history_months": len(fc.history),
               "method": fc.method, "holdout": bt.holdout if bt else None,
               "winner_mae": from_float(bt.winner_mae) if bt else None,
               "naive_mae": from_float(bt.naive_mae) if bt else None,
               "winner_mase": None if not bt or bt.mase is None else round(bt.mase, 3),
               "naive_mase": None if not bt or bt.naive_mase is None else round(bt.naive_mase, 3),
               "beats_naive": bt.beats_naive if bt else False,
               "note": bt.note if bt else "history too short to backtest; naive used"}
        for name in ("naive", "run_rate", "seasonal_naive", "ses", "holt_winters"):
            row[f"mae_{name}"] = from_float(bt.scores[name]) if bt and name in bt.scores else None
        rows.append(row)
    return rows


def forecast_rows(pack: Pack) -> list[dict]:
    rows = []
    for key, fc in pack.forecasts.items():
        for month, p, lo, hi in zip(fc.future_months, fc.point, fc.lower, fc.upper, strict=True):
            rows.append({"account": key, "month": month, "method": fc.method, "forecast": from_float(p),
                         "low_80": from_float(lo), "high_80": from_float(hi)})
    return rows


def outlook_rows(pack: Pack) -> list[dict]:
    return [{"key": o.key, "line": o.label, "level": o.level, "ytd_actual": o.ytd_actual,
             "forecast_rest_of_year": o.forecast_rest, "fy_outlook": o.fy_outlook, "fy_budget": o.fy_budget,
             "outlook_variance": o.variance, "favorable_variance": o.favorable_variance,
             "rest_low_80": o.lower_rest, "rest_high_80": o.upper_rest} for o in pack.outlook]


def unmapped_rows(pack: Pack) -> list[dict]:
    return [{"source_account": u.source_account, "source_name": u.source_name, "lines": u.lines,
             "total_as_exported": u.total, "first_month": u.first_month, "last_month": u.last_month}
            for u in pack.actuals.unmapped]


def detail_rows(pack: Pack) -> list[dict]:
    """GL lines behind every line with a material month variance, for drilldown."""
    keys = {a for ln in pack.lines if ln.level in {"account", "group"} and ln.scopes["month"].material
            for a in ln.accounts}
    lines = [ln for ln in pack.actuals.lines if ln.month == pack.as_of and ln.account in keys]
    lines.sort(key=lambda ln: (ln.account, -abs(ln.natural)))
    return [{"account": ln.account, "line": pack.result.line(ln.account).label, "date": ln.date,
             "source_account": ln.source_account, "vendor": ln.vendor, "description": ln.description,
             "amount": ln.natural} for ln in lines]


TABLES = {
    "pl": pl_rows, "material": material_rows, "commentary": comment_rows, "flex": flex_rows, "pvm": pvm_rows,
    "backtest": backtest_rows, "forecast": forecast_rows, "outlook": outlook_rows, "unmapped": unmapped_rows,
    "detail": detail_rows,
}


def _plain(value: object) -> object:
    if isinstance(value, Decimal):
        return str(value)
    if value is None:
        return ""
    return value


def write_csv(path: Path, rows: list[dict]) -> None:
    headers: list[str] = []
    for row in rows:
        headers += [k for k in row if k not in headers]
    with Path(path).open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([guard(_plain(row.get(h))) for h in headers])


def write_csvs(pack: Pack, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, fn in TABLES.items():
        path = out_dir / f"{name}.csv"
        write_csv(path, fn(pack))
        paths.append(path)
    return paths


def _json_default(value: object) -> object:
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(type(value).__name__)


def pack_dict(pack: Pack) -> dict:
    return {
        "company": pack.company,
        "as_of": pack.as_of,
        "as_of_label": periods.label(pack.as_of),
        "fiscal_year_start_month": pack.cfg.fy_start_month,
        "scope_months": pack.result.scope_months,
        "inputs": pack.inputs,
        "warnings": pack.warnings,
        "notes": "Amounts are Decimal strings in natural sign (revenue and costs positive). "
                 "Commentary entries are drafts to edit.",
        **{name: fn(pack) for name, fn in TABLES.items()},
    }


def write_json(pack: Pack, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pack_dict(pack), indent=2, default=_json_default), encoding="utf-8")
    return path
