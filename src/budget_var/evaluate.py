"""Evaluation on synthetic companies (see synth.py for what that data can and cannot show).

1. Forecast: for every account, hold out the last 6 months of 2026 (outer
   test). The tool picks a method using only the first 30 months (its own
   inner holdout), then forecasts the outer test. Reported per series type:
   mean MASE of each fixed method, of the tool's pick, and how often the pick
   beat naive on the outer test.
2. Variance flags: month-level material flags for every account and every
   month of 2026 up to `as_of`, from the full file pipeline (CSV in, mapping,
   signs, thresholds), against the noise-free injected deviations.
"""

from __future__ import annotations

import tempfile
from collections import defaultdict
from pathlib import Path
from statistics import mean

from . import config as config_mod
from . import periods, synth
from .forecast import METHODS, backtest, mae, mase_scale, min_points
from .pack import build
from .variance import compute

SEEDS = (1, 2, 3)
ORDER = ["seasonal", "trend", "flat", "spiky", "driver"]


def forecast_eval(seeds=SEEDS, holdout: int = 6, m: int = 12) -> dict:
    per_type: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    wins: dict[str, list[bool]] = defaultdict(list)
    picks: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for seed in seeds:
        company = synth.generate(seed)
        for code, kind in company.series_type.items():
            y = synth.full_series(company, code)
            train, test = y[:-holdout], y[-holdout:]
            scale = mase_scale(train, m)
            if scale is None:
                continue
            scores = {}
            for name, fn in METHODS.items():
                if len(train) >= min_points(name, m):
                    scores[name] = mae(test, fn(train, holdout, m))
                    per_type[kind][name].append(scores[name] / scale)
            bt = backtest(train, list(METHODS), holdout, m)
            pick = bt.winner if bt else "naive"
            picks[kind][pick] += 1
            per_type[kind]["selected"].append(scores[pick] / scale)
            wins[kind].append(scores[pick] < scores["naive"])
    return {"per_type": per_type, "wins": wins, "picks": picks, "seeds": list(seeds)}


def variance_eval(seeds=SEEDS, as_of: str = "2026-09") -> list[dict]:
    rows = []
    for seed in seeds:
        company = synth.generate(seed, as_of)
        with tempfile.TemporaryDirectory() as tmp:
            paths = synth.write(company, Path(tmp))
            cfg = config_mod.load(paths["config"])
            pack = build(coa_path=paths["coa"], budget_path=paths["budget"], gl_path=paths["gl"],
                         drivers_path=paths["drivers"], cfg=cfg, as_of=as_of)
        truth = company.truth(cfg)
        flagged = set()
        for month in periods.month_range(f"{synth.BUDGET_YEAR}-01", as_of):
            res = compute(pack.actuals.by_account, pack.budget, pack.coa, cfg, month)
            flagged |= {(ln.key, month) for ln in res.lines
                        if ln.level == "account" and ln.scopes["month"].material}
        tp, fp, fn = len(flagged & truth), len(flagged - truth), len(truth - flagged)
        unmapped = [u.source_account for u in pack.actuals.unmapped]
        rows.append({"seed": seed, "truth": len(truth), "flagged": len(flagged), "tp": tp, "fp": fp, "fn": fn,
                     "precision": tp / (tp + fp) if tp + fp else 1.0, "recall": tp / (tp + fn) if tp + fn else 1.0,
                     "unmapped_found": unmapped == [synth.UNMAPPED_CODE],
                     "fp_cells": sorted(flagged - truth), "fn_cells": sorted(truth - flagged)})
    return rows


def render(fc: dict, var: list[dict]) -> str:
    names = list(METHODS)
    out = ["## Forecast backtest (outer holdout: last 6 months, MASE, lower is better)", "",
           f"Seeds {', '.join(map(str, fc['seeds']))}. MASE scale: training-data seasonal-naive error. "
           "`selected` is the method the tool picked from its inner holdout on the first 30 months. "
           "The last column counts series where the pick had a strictly lower outer-holdout MAE than naive; "
           "a pick of naive itself counts as not beating it.", "",
           "| series type | n | " + " | ".join(names) + " | selected | selected beat naive |",
           "|---|---|" + "---|" * len(names) + "---|---|"]
    for kind in ORDER:
        data = fc["per_type"].get(kind)
        if not data:
            continue
        cells = [f"{mean(data[n]):.2f}" if data.get(n) else "n/a" for n in names]
        w = fc["wins"][kind]
        out.append(f"| {kind} | {len(w)} | " + " | ".join(cells) +
                   f" | {mean(data['selected']):.2f} | {sum(w)}/{len(w)} |")
    out += ["", "Methods the tool picked, by series type:", ""]
    for kind in ORDER:
        if kind in fc["picks"]:
            pk = ", ".join(f"{k} {v}" for k, v in sorted(fc["picks"][kind].items(), key=lambda kv: -kv[1]))
            out.append(f"- {kind}: {pk}")
    out += ["", "## Variance flags vs injected ground truth (account x month, Jan to Sep 2026)", "",
            "| seed | truth | flagged | TP | FP | FN | precision | recall | unmapped account found |",
            "|---|---|---|---|---|---|---|---|---|"]
    for r in var:
        out.append(f"| {r['seed']} | {r['truth']} | {r['flagged']} | {r['tp']} | {r['fp']} | {r['fn']} | "
                   f"{r['precision']:.2f} | {r['recall']:.2f} | {'yes' if r['unmapped_found'] else 'no'} |")
    misses = [(r["seed"], c) for r in var for c in r["fp_cells"]]
    lost = [(r["seed"], c) for r in var for c in r["fn_cells"]]
    if misses:
        out += ["", "False positives (seed, account, month): " +
                "; ".join(f"{s} {a} {m}" for s, (a, m) in misses)]
    if lost:
        out += ["", "False negatives (seed, account, month): " +
                "; ".join(f"{s} {a} {m}" for s, (a, m) in lost)]
    return "\n".join(out) + "\n"


def run(seeds=SEEDS) -> str:
    return render(forecast_eval(seeds), variance_eval(seeds))
