"""TOML configuration: column mapping, account mapping rules, materiality, forecast settings."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .money import parse_money

METHODS = ("naive", "run_rate", "seasonal_naive", "ses", "holt_winters")


@dataclass(frozen=True)
class Materiality:
    """A variance is material when it clears the percent AND the absolute threshold.

    `mode = "or"` relaxes that to either threshold. When the budget is zero the
    percent test cannot be computed and counts as passed for any nonzero variance.
    """

    pct: Decimal = Decimal("10")
    abs: Decimal = Decimal("1000")
    mode: str = "and"


@dataclass(frozen=True)
class MappingRule:
    match: str  # exact | prefix | regex
    pattern: str
    account: str


@dataclass
class Config:
    company: str = "Example Company"
    fy_start_month: int = 1
    sign_convention: str = "debit_positive"  # debit_positive | natural
    dayfirst: bool = False
    tb_mode: str = "activity"  # activity | ytd_balance
    budget_year: int | None = None
    columns: dict[str, dict[str, str]] = field(default_factory=dict)
    rules: list[MappingRule] = field(default_factory=list)
    materiality: Materiality = field(default_factory=Materiality)
    group_materiality: dict[str, Materiality] = field(default_factory=dict)
    holdout: int = 6
    season_length: int = 12
    methods: tuple[str, ...] = METHODS
    commentary_top_n: int = 2

    def rule_for(self, group: str) -> Materiality:
        return self.group_materiality.get(group, self.materiality)


def _materiality(raw: dict, base: Materiality) -> Materiality:
    mode = str(raw.get("mode", base.mode)).lower()
    if mode not in {"and", "or"}:
        raise ValueError(f"materiality mode must be 'and' or 'or', got {mode!r}")
    pct = parse_money(raw.get("pct", base.pct))
    absolute = parse_money(raw.get("abs", base.abs))
    if pct < 0 or absolute < 0:
        raise ValueError("materiality thresholds must be zero or positive")
    return Materiality(pct=pct, abs=absolute, mode=mode)


def from_dict(data: dict) -> Config:
    cfg = Config()
    company = data.get("company", {})
    cfg.company = str(company.get("name", cfg.company))
    cfg.fy_start_month = int(company.get("fiscal_year_start_month", 1))
    if not 1 <= cfg.fy_start_month <= 12:
        raise ValueError("fiscal_year_start_month must be 1 to 12")

    inp = data.get("input", {})
    cfg.sign_convention = str(inp.get("sign_convention", cfg.sign_convention))
    if cfg.sign_convention not in {"debit_positive", "natural"}:
        raise ValueError("sign_convention must be 'debit_positive' or 'natural'")
    cfg.dayfirst = bool(inp.get("dayfirst", False))
    cfg.tb_mode = str(inp.get("tb_mode", cfg.tb_mode))
    if cfg.tb_mode not in {"activity", "ytd_balance"}:
        raise ValueError("tb_mode must be 'activity' or 'ytd_balance'")
    if "budget_year" in inp:
        cfg.budget_year = int(inp["budget_year"])

    cfg.columns = {kind: {k: str(v) for k, v in cols.items()} for kind, cols in data.get("columns", {}).items()}

    for raw in data.get("mapping", []):
        match = str(raw.get("match", "exact")).lower()
        if match not in {"exact", "prefix", "regex"}:
            raise ValueError(f"mapping match must be exact, prefix or regex, got {match!r}")
        cfg.rules.append(MappingRule(match, str(raw["pattern"]), str(raw["account"])))

    mat = dict(data.get("materiality", {}))
    groups = mat.pop("groups", {})
    cfg.materiality = _materiality(mat, Materiality())
    cfg.group_materiality = {name: _materiality(v, cfg.materiality) for name, v in groups.items()}

    fc = data.get("forecast", {})
    cfg.holdout = int(fc.get("holdout", cfg.holdout))
    cfg.season_length = int(fc.get("season_length", cfg.season_length))
    if cfg.holdout < 1 or cfg.season_length < 2:
        raise ValueError("forecast holdout must be >= 1 and season_length >= 2")
    methods = tuple(fc.get("methods", cfg.methods))
    unknown = set(methods) - set(METHODS)
    if unknown:
        raise ValueError(f"unknown forecast methods: {sorted(unknown)}")
    cfg.methods = methods if "naive" in methods else ("naive", *methods)

    cfg.commentary_top_n = int(data.get("commentary", {}).get("top_contributors", cfg.commentary_top_n))
    return cfg


def load(path: Path | None) -> Config:
    if path is None:
        return Config()
    with Path(path).open("rb") as fh:
        return from_dict(tomllib.load(fh))
