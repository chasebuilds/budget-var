"""Rolling forecast with per-series method selection by holdout backtest.

Floats are used only in this module. Results go back to money with
`money.from_float` (repr, then half-up to cents).

Methods (y_t is the monthly series, m the season length, h the step ahead)
- naive:           yhat_{T+h} = y_T
- run_rate:        yhat_{T+h} = mean(y_{T-2}, y_{T-1}, y_T)
- seasonal_naive:  yhat_{T+h} = y_{T+h-m*k}, k = ceil(h/m)
- ses:             l_t = a*y_t + (1-a)*l_{t-1}, l_0 = y_0;  yhat_{T+h} = l_T
- holt_winters (additive):
    l_t = a*(y_t - s_{t-m}) + (1-a)*(l_{t-1} + b_{t-1})
    b_t = B*(l_t - l_{t-1}) + (1-B)*b_{t-1}
    s_t = g*(y_t - l_t) + (1-g)*s_{t-m}
    yhat_{T+h} = l_T + h*b_T + s_{T+h-m*k}
  initialised from the first two seasons: l = mean(season 1),
  b = (mean(season 2) - mean(season 1)) / m, s_i = y_i - l for i < m;
  updates run from t = m. Needs 2m points.
Smoothing parameters are picked by grid search on one-step-ahead in-sample
squared error.

Selection: the last `holdout` months are held out; every eligible method is
fit on the rest and scored by MAE on the holdout. The winner must have a
strictly lower MAE than naive, otherwise naive is used and the result says so.
MASE = MAE / mean |y_t - y_{t-m}| over the training data (seasonal naive
in-sample error), or lag 1 when the training data is shorter than m+1.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

Z80 = 1.2816  # two-sided 80% normal quantile

SES_GRID = [round(0.05 * i, 2) for i in range(1, 20)]
HW_ALPHA = [0.1, 0.2, 0.4, 0.6, 0.8]
HW_BETA = [0.01, 0.05, 0.1, 0.2]
HW_GAMMA = [0.05, 0.1, 0.2, 0.4]


def naive(y: Sequence[float], h: int, m: int = 12) -> list[float]:
    return [float(y[-1])] * h


def run_rate(y: Sequence[float], h: int, m: int = 12, k: int = 3) -> list[float]:
    tail = y[-k:]
    return [sum(tail) / len(tail)] * h


def seasonal_naive(y: Sequence[float], h: int, m: int = 12) -> list[float]:
    n = len(y)
    return [float(y[n - m + (i % m)]) for i in range(h)]


def ses_fit(y: Sequence[float], alpha: float) -> tuple[float, float]:
    """Return (final level, one-step SSE)."""
    level, sse = float(y[0]), 0.0
    for value in y[1:]:
        sse += (value - level) ** 2
        level = alpha * value + (1 - alpha) * level
    return level, sse


def ses(y: Sequence[float], h: int, m: int = 12) -> list[float]:
    best = min(SES_GRID, key=lambda a: ses_fit(y, a)[1])
    return [ses_fit(y, best)[0]] * h


@dataclass
class HWState:
    level: float
    trend: float
    season: list[float]
    t: int  # index of the last observation absorbed
    sse: float


def hw_fit(y: Sequence[float], m: int, alpha: float, beta: float, gamma: float) -> HWState:
    if len(y) < 2 * m:
        raise ValueError(f"Holt-Winters needs {2 * m} points, got {len(y)}")
    first = sum(y[:m]) / m
    second = sum(y[m:2 * m]) / m
    level, trend = first, (second - first) / m
    season = [float(v) - first for v in y[:m]]
    sse = 0.0
    for t in range(m, len(y)):
        j = t % m
        pred = level + trend + season[j]
        sse += (y[t] - pred) ** 2
        new_level = alpha * (y[t] - season[j]) + (1 - alpha) * (level + trend)
        trend = beta * (new_level - level) + (1 - beta) * trend
        season[j] = gamma * (y[t] - new_level) + (1 - gamma) * season[j]
        level = new_level
    return HWState(level, trend, season, len(y) - 1, sse)


def hw_forecast(state: HWState, h: int, m: int) -> list[float]:
    return [state.level + k * state.trend + state.season[(state.t + k) % m] for k in range(1, h + 1)]


def holt_winters(y: Sequence[float], h: int, m: int = 12) -> list[float]:
    best = min(
        ((a, b, g) for a in HW_ALPHA for b in HW_BETA for g in HW_GAMMA),
        key=lambda p: hw_fit(y, m, *p).sse,
    )
    return hw_forecast(hw_fit(y, m, *best), h, m)


Method = Callable[[Sequence[float], int, int], list[float]]
METHODS: dict[str, Method] = {
    "naive": naive,
    "run_rate": run_rate,
    "seasonal_naive": seasonal_naive,
    "ses": ses,
    "holt_winters": holt_winters,
}


def min_points(method: str, m: int) -> int:
    return {"naive": 1, "run_rate": 3, "seasonal_naive": m, "ses": 2, "holt_winters": 2 * m}[method]


def mase_scale(train: Sequence[float], m: int) -> float | None:
    lag = m if len(train) > m else 1
    diffs = [abs(train[t] - train[t - lag]) for t in range(lag, len(train))]
    if not diffs:
        return None
    scale = sum(diffs) / len(diffs)
    return scale if scale > 0 else None


def mae(actual: Sequence[float], pred: Sequence[float]) -> float:
    return sum(abs(a - p) for a, p in zip(actual, pred, strict=True)) / len(actual)


@dataclass
class Backtest:
    holdout: int
    scores: dict[str, float]  # method -> holdout MAE
    winner: str
    winner_mae: float
    naive_mae: float
    mase: float | None
    naive_mase: float | None
    beats_naive: bool
    errors: list[float]  # winner's holdout errors (actual - forecast)
    note: str = ""


def backtest(y: Sequence[float], methods: Sequence[str], holdout: int, m: int = 12) -> Backtest | None:
    """Score each method on the last `holdout` points. None when too short to test."""
    n = len(y)
    if n - holdout < 3:
        return None
    train, test = list(y[: n - holdout]), list(y[n - holdout:])
    scores, preds = {}, {}
    for name in methods:
        if len(train) < min_points(name, m):
            continue
        preds[name] = METHODS[name](train, holdout, m)
        scores[name] = mae(test, preds[name])
    naive_mae = scores["naive"]
    contenders = {k: v for k, v in scores.items() if k != "naive"}
    best = min(contenders, key=contenders.get) if contenders else "naive"
    beats = bool(contenders) and contenders[best] < naive_mae
    winner = best if beats else "naive"
    note = "" if beats else "no method beat naive on the holdout; naive is used"
    scale = mase_scale(train, m)
    return Backtest(
        holdout=holdout, scores=scores, winner=winner, winner_mae=scores[winner], naive_mae=naive_mae,
        mase=None if scale is None else scores[winner] / scale,
        naive_mase=None if scale is None else naive_mae / scale,
        beats_naive=beats, errors=[a - p for a, p in zip(test, preds[winner], strict=True)], note=note,
    )


@dataclass
class SeriesForecast:
    key: str
    history: list[float]
    months: list[str]  # history months
    future_months: list[str]
    point: list[float]
    lower: list[float] = field(default_factory=list)
    upper: list[float] = field(default_factory=list)
    backtest: Backtest | None = None
    method: str = "naive"
    rmse: float = 0.0


def forecast_series(key: str, months: list[str], y: Sequence[float], future_months: list[str],
                    methods: Sequence[str], holdout: int, m: int = 12) -> SeriesForecast:
    """Pick a method by backtest, refit on all history, forecast `future_months`.

    The fan is a heuristic 80% band: +/- 1.2816 x holdout RMSE x sqrt(h).
    It assumes errors are roughly normal and grow like a random walk.
    """
    bt = backtest(y, methods, holdout, m)
    method = bt.winner if bt else "naive"
    h = len(future_months)
    point = METHODS[method](list(y), h, m) if h else []
    rmse = math.sqrt(sum(e * e for e in bt.errors) / len(bt.errors)) if bt else 0.0
    lower = [p - Z80 * rmse * math.sqrt(k + 1) for k, p in enumerate(point)]
    upper = [p + Z80 * rmse * math.sqrt(k + 1) for k, p in enumerate(point)]
    return SeriesForecast(key, list(y), months, future_months, point, lower, upper, bt, method, rmse)
