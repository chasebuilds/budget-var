## Forecast backtest (outer holdout: last 6 months, MASE, lower is better)

Seeds 1, 2, 3. MASE scale: training-data seasonal-naive error. `selected` is the method the tool picked from its inner holdout on the first 30 months. The last column counts series where the pick had a strictly lower outer-holdout MAE than naive; a pick of naive itself counts as not beating it.

| series type | n | naive | run_rate | seasonal_naive | ses | holt_winters | selected | selected beat naive |
|---|---|---|---|---|---|---|---|---|
| seasonal | 9 | 3.16 | 2.88 | 1.47 | 3.03 | 1.13 | 1.09 | 9/9 |
| trend | 9 | 0.88 | 1.12 | 1.53 | 1.00 | 1.23 | 1.08 | 2/9 |
| flat | 9 | 1.38 | 0.95 | 1.11 | 0.85 | 1.10 | 1.04 | 5/9 |
| spiky | 6 | 3.04 | 3.51 | 4.30 | 5.43 | 4.42 | 5.13 | 2/6 |
| driver | 21 | 1.82 | 1.76 | 1.31 | 1.77 | 0.59 | 0.59 | 21/21 |

Methods the tool picked, by series type:

- seasonal: holt_winters 7, seasonal_naive 1, ses 1
- trend: naive 4, holt_winters 3, run_rate 2
- flat: run_rate 2, naive 2, seasonal_naive 2, holt_winters 2, ses 1
- spiky: holt_winters 3, naive 1, run_rate 1, seasonal_naive 1
- driver: holt_winters 21

## Variance flags vs injected ground truth (account x month, Jan to Sep 2026)

| seed | truth | flagged | TP | FP | FN | precision | recall | unmapped account found |
|---|---|---|---|---|---|---|---|---|
| 1 | 27 | 26 | 26 | 0 | 1 | 1.00 | 0.96 | yes |
| 2 | 25 | 24 | 23 | 1 | 2 | 0.96 | 0.92 | yes |
| 3 | 24 | 24 | 24 | 0 | 0 | 1.00 | 1.00 | yes |

False positives (seed, account, month): 2 6330 2026-06

False negatives (seed, account, month): 1 5100 2026-05; 2 5100 2026-07; 2 5100 2026-09
