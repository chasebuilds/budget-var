"""Command line: `budget-var run | generate | eval`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, config, periods, synth
from .tables import ColumnError

FORMATS = ("xlsx", "csv", "json", "html")


def _run(args: argparse.Namespace) -> int:
    from . import export
    from .pack import build

    cfg = config.load(args.config)
    pack = build(coa_path=args.coa, budget_path=args.budget, gl_path=args.gl, tb_path=args.tb,
                 drivers_path=args.drivers, cfg=cfg, as_of=args.period)
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    formats = [f.strip() for f in args.format.split(",") if f.strip()]
    bad = set(formats) - set(FORMATS)
    if bad:
        raise SystemExit(f"unknown format(s): {sorted(bad)}; choose from {FORMATS}")
    written = []
    if "csv" in formats:
        written += export.write_csvs(pack, out / "csv")
    if "json" in formats:
        written.append(export.write_json(pack, out / "pack.json"))
    if "xlsx" in formats:
        from .xlsx import write_xlsx

        written.append(write_xlsx(pack, out / "variance-pack.xlsx"))
    if "html" in formats:
        from .report_html import write_html

        written.append(write_html(pack, out / "report.html"))

    material = [ln for ln in pack.lines if ln.level == "account" and ln.scopes["month"].material]
    ni = pack.result.line("net_income").scopes["month"]
    print(f"{pack.company}: {periods.label(pack.as_of)}")
    print(f"  net income {ni.actual} vs budget {ni.budget} ({ni.status})")
    print(f"  material account variances this month: {len(material)}")
    print(f"  unmapped GL accounts: {len(pack.actuals.unmapped)}")
    for w in pack.warnings:
        print(f"  warning: {w}")
    print(f"  wrote {len(written)} file(s) under {out.name}/")
    return 0


def _generate(args: argparse.Namespace) -> int:
    company = synth.generate(args.seed, args.as_of)
    paths = synth.write(company, args.out)
    print(f"Synthetic data for {synth.COMPANY} (seed {args.seed}, through {args.as_of}):")
    for name, path in paths.items():
        print(f"  {name}: {path.name}")
    print(f"Try: budget-var run --gl {args.out.as_posix()}/gl.csv --budget {args.out.as_posix()}/budget.csv "
          f"--coa {args.out.as_posix()}/coa.csv --drivers {args.out.as_posix()}/drivers.csv "
          f"--config {args.out.as_posix()}/budget-var.toml --out out")
    return 0


def _eval(args: argparse.Namespace) -> int:
    from . import evaluate

    seeds = tuple(int(s) for s in args.seeds.split(","))
    text = evaluate.run(seeds)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="budget-var", description="Budget vs actual variance packs and rolling forecasts.")
    p.add_argument("--version", action="version", version=f"budget-var {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="build a variance pack")
    src = r.add_mutually_exclusive_group(required=True)
    src.add_argument("--gl", type=Path, help="GL detail export (CSV or xlsx)")
    src.add_argument("--tb", type=Path, help="monthly trial balance (CSV or xlsx)")
    r.add_argument("--budget", type=Path, required=True)
    r.add_argument("--coa", type=Path, required=True, help="chart of accounts with type and group")
    r.add_argument("--drivers", type=Path, help="optional driver data (units, headcount)")
    r.add_argument("--config", type=Path, help="TOML config")
    r.add_argument("--period", help="month to report, e.g. 2026-09 (default: latest month with actuals)")
    r.add_argument("--out", type=Path, default=Path("out"))
    r.add_argument("--format", default="xlsx,csv,json,html", help=f"comma list from {','.join(FORMATS)}")
    r.set_defaults(fn=_run)

    g = sub.add_parser("generate", help="write a synthetic company's GL, TB, budget, chart and drivers")
    g.add_argument("--out", type=Path, default=Path("examples/synthetic"))
    g.add_argument("--seed", type=int, default=7)
    g.add_argument("--as-of", default="2026-06")
    g.set_defaults(fn=_generate)

    e = sub.add_parser("eval", help="forecast backtest and variance-flag evaluation on synthetic data")
    e.add_argument("--seeds", default="1,2,3")
    e.add_argument("--out", type=Path, help="also write the markdown tables here")
    e.set_defaults(fn=_eval)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.fn(args)
    except (ColumnError, ValueError, FileNotFoundError) as exc:
        print(f"budget-var: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
