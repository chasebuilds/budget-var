import math

import pytest

from budget_var.forecast import (
    backtest,
    forecast_series,
    hw_fit,
    hw_forecast,
    mase_scale,
    naive,
    run_rate,
    seasonal_naive,
    ses_fit,
)
from budget_var.money import from_float


def test_holt_winters_matches_hand_computation():
    """y = 1,3,2,4,3,5, m = 2, alpha = beta = gamma = 0.5.

    Init: l = mean(1,3) = 2, b = (mean(2,4) - mean(1,3)) / 2 = 0.5, s = [-1, 1].
    t=2 (y=2, j=0): l = .5(2+1) + .5(2+.5) = 2.75; b = .5(.75) + .5(.5) = .625; s0 = .5(2-2.75) + .5(-1) = -.875
    t=3 (y=4, j=1): l = .5(4-1) + .5(2.75+.625) = 3.1875; b = .53125; s1 = .90625
    t=4 (y=3, j=0): l = .5(3+.875) + .5(3.1875+.53125) = 3.796875; b = .5703125; s0 = -.8359375
    t=5 (y=5, j=1): l = .5(5-.90625) + .5(3.796875+.5703125) = 4.23046875; b = .501953125; s1 = .837890625
    h=1: 4.23046875 + .501953125 - .8359375 = 3.896484375
    h=2: 4.23046875 + 2(.501953125) + .837890625 = 6.072265625
    """
    state = hw_fit([1, 3, 2, 4, 3, 5], 2, 0.5, 0.5, 0.5)
    assert state.level == pytest.approx(4.23046875)
    assert state.trend == pytest.approx(0.501953125)
    assert state.season == pytest.approx([-0.8359375, 0.837890625])
    assert hw_forecast(state, 2, 2) == pytest.approx([3.896484375, 6.072265625])


def test_holt_winters_needs_two_seasons():
    with pytest.raises(ValueError):
        hw_fit([1, 2, 3], 2, 0.5, 0.5, 0.5)


def test_ses_hand_computation():
    # l0 = 10; error 2, l1 = 11; error 0, l2 = 11
    assert ses_fit([10, 12, 11], 0.5) == (11.0, 4.0)


def test_simple_methods():
    y = [1, 2, 3, 4, 5, 6]
    assert naive(y, 2) == [6.0, 6.0]
    assert run_rate(y, 1) == [5.0]
    assert seasonal_naive(y, 4, m=3) == [4, 5, 6, 4]


def test_mase_scale_uses_seasonal_lag_when_possible():
    y = [float(i % 4) for i in range(10)]  # perfectly seasonal with m = 4
    assert mase_scale(y, 4) is None  # zero seasonal error -> undefined
    assert mase_scale([1.0, 3.0, 2.0], 12) == pytest.approx(1.5)  # falls back to lag 1


def test_backtest_keeps_naive_when_nothing_beats_it():
    y = [10.0] * 20 + [50.0] * 10  # a level shift: the last value is the best guess
    bt = backtest(y, ["naive", "run_rate", "seasonal_naive", "ses", "holt_winters"], holdout=6, m=12)
    assert bt.winner == "naive"
    assert not bt.beats_naive
    assert "naive" in bt.note
    assert bt.winner_mae == bt.naive_mae == 0.0


def test_backtest_picks_seasonal_method_on_seasonal_series():
    y = [100 + 30 * math.sin(2 * math.pi * t / 12) + 0.5 * t for t in range(36)]
    bt = backtest(y, ["naive", "run_rate", "seasonal_naive", "ses", "holt_winters"], holdout=6, m=12)
    assert bt.winner in {"seasonal_naive", "holt_winters"}
    assert bt.beats_naive and bt.winner_mae < bt.naive_mae
    assert bt.mase is not None and bt.mase < bt.naive_mase


def test_backtest_skips_methods_without_enough_history():
    y = [float(v) for v in range(1, 16)]  # 15 points, train 9: no seasonal naive, no Holt-Winters
    bt = backtest(y, ["naive", "run_rate", "seasonal_naive", "ses", "holt_winters"], holdout=6, m=12)
    assert set(bt.scores) == {"naive", "run_rate", "ses"}


def test_short_history_falls_back_to_naive():
    fc = forecast_series("x", ["2026-01", "2026-02", "2026-03"], [1.0, 2.0, 3.0], ["2026-04"],
                         ["naive", "ses"], holdout=6)
    assert fc.backtest is None and fc.method == "naive" and fc.point == [3.0]


def test_fan_band_widens_with_horizon():
    y = [100 + 30 * math.sin(2 * math.pi * t / 12) + (t % 3) for t in range(36)]
    fc = forecast_series("x", [f"m{i}" for i in range(36)], y, ["a", "b", "c"],
                         ["naive", "seasonal_naive", "holt_winters"], holdout=6)
    widths = [u - lo for lo, u in zip(fc.lower, fc.upper, strict=True)]
    assert widths == sorted(widths) and widths[0] > 0


def test_float_back_to_money_rounding():
    assert str(from_float(2.675)) == "2.68"  # repr is '2.675', half-up
    assert str(from_float(-1.005)) == "-1.01"
    assert str(from_float(0.1 + 0.2)) == "0.30"
