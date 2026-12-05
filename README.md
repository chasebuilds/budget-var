# budget-var

Offline budget-vs-actual and forecasting for small businesses and bookkeepers. Point it at a general ledger
(or monthly trial balance) export, a budget and a chart of accounts, and it builds a monthly variance pack:
month, quarter-to-date and year-to-date variances with favorable/unfavorable signs, materiality flags, flex
budget and price-volume-mix splits, a rolling forecast to year end chosen by backtest, drafted commentary for
material lines, and an unmapped-accounts report. Output goes to xlsx, CSV, JSON and a self-contained HTML page.

Runs on the Python standard library. `openpyxl` is optional and only needed for xlsx in or out. Nothing is
sent anywhere; the HTML report makes no external requests.

> **About the data.** Every number in this README, the screenshots, `examples/` and `docs/` comes from a
> synthetic company ("Larkspur Sample Supply Co.", fictional, with placeholder vendor names) produced by
> `budget-var generate`. One author wrote both the generator and the tool, so the evaluation shows the tool
> behaves as designed on data shaped the way that author expected. It is not evidence about real ledgers.

![Overview](docs/overview.png)

| Variances and commentary drafts | Forecast fan and backtest |
|---|---|
| ![Variances](docs/variances.png) | ![Forecast](docs/forecast.png) |
| **P&L vs budget** | **Dark theme** |
| ![P&L](docs/pl.png) | ![Dark](docs/overview-dark.png) |

A rendered sample is in [`docs/sample-report.html`](docs/sample-report.html) (open it locally); phone layout:
[`docs/mobile.png`](docs/mobile.png).

## Install

```bash
pip install -e .            # stdlib only: CSV in, CSV/JSON/HTML out
pip install -e ".[xlsx]"    # adds openpyxl for .xlsx input and the xlsx pack
pip install -e ".[dev]"     # pytest, ruff, openpyxl
```

Python 3.11 or newer (uses `tomllib`).

## Quick start

```bash
budget-var generate --out examples/synthetic          # synthetic GL, TB, budget, chart, drivers, config
budget-var run --gl examples/synthetic/gl.csv \
               --budget examples/synthetic/budget.csv \
               --coa examples/synthetic/coa.csv \
               --drivers examples/synthetic/drivers.csv \
               --config examples/synthetic/budget-var.toml \
               --out out
```

```
Larkspur Sample Supply Co. (fictional): June 2026
  net income 30065.68 vs budget 9941.45 (favorable)
  material account variances this month: 5
  unmapped GL accounts: 1
  warning: 1 unmapped GL account(s), 3555.49 excluded from the P&L; see the unmapped accounts report
  wrote 13 file(s) under out/
```

Use `--tb file.csv` instead of `--gl` for a trial balance, `--period 2026-03` to report an earlier month
(default: latest month with actuals), and `--format csv,json` to pick outputs (default all four).
`budget-var eval` reruns the evaluation below.

## Inputs

| File | Needs | Notes |
|---|---|---|
| GL detail | date, account, and amount or debit/credit | vendor, description and account name are optional but feed the commentary |
| Trial balance | account, period, and balance/amount or debit/credit | `tb_mode = "activity"` (monthly movement) or `"ytd_balance"` (P&L balances that reset each fiscal year; the tool differences them) |
| Budget | account plus either month + amount columns (long) or one column per month (wide) | natural signs: revenue and costs both positive. Bare `Jan`..`Dec` headers need `[input] budget_year` |
| Chart of accounts | account, type, optionally name and group | types: revenue, COGS, opex, other income, other (expense); group is the rollup line |
| Drivers (optional) | account, month, budget units, actual units, optionally driver name | units or headcount; turns on flex budgets and price-volume-mix |

CSV (comma, semicolon, tab or pipe, sniffed) or `.xlsx`. Headers are matched case- and punctuation-insensitively
against synonyms (`Posting Date`, `Txn Date`, `GL Account`, `Payee`, `Dr`/`Cr`, ...). Money cells accept `$1,234.50`,
`(1,234.50)` and `1234.50-`.

### Config (TOML)

```toml
[company]
name = "Example Co"
fiscal_year_start_month = 1

[input]
sign_convention = "debit_positive"   # GL/TB exports: expenses positive, revenue negative. Or "natural".
tb_mode = "ytd_balance"

[columns.gl]                          # only when auto-detect misses a header
date = "Posting Date"

[[mapping]]                           # source code -> chart account
match = "regex"                       # exact | prefix | regex
pattern = '^6100-\d{2}$'
account = "6100"

[[mapping]]
match = "prefix"
pattern = "1"
account = "@ignore"                   # drop balance-sheet ranges on purpose

[materiality]                         # default for every group
pct = 10
abs = 1000
mode = "and"                          # material only when BOTH thresholds are cleared ("or" relaxes it)

[materiality.groups."Marketing"]      # per-group override; unset keys inherit the default
pct = 12
abs = 1500

[forecast]
holdout = 6
season_length = 12
methods = ["naive", "run_rate", "seasonal_naive", "ses", "holt_winters"]
```

Mapping order: a code that is already a chart account maps to itself; then exact rules; then prefix rules,
longest first; then regex rules in file order. Anything left is **unmapped**: it is listed with line count,
total and month range, and excluded from every number until a rule maps it. The tool never guesses.

## Outputs

| Output | Contents |
|---|---|
| `variance-pack.xlsx` | Summary; P&L vs Budget (month, QTD, YTD; red/green conditional formatting on material variances, frozen panes, money formats); Commentary; Flex and PVM; Detail (GL lines behind material lines); Forecast (backtest + monthly forecast); Outlook; Unmapped |
| `csv/*.csv` | `pl`, `material`, `commentary`, `flex`, `pvm`, `backtest`, `forecast`, `outlook`, `unmapped`, `detail` |
| `pack.json` | everything above; money as Decimal strings |
| `report.html` | one file, no external requests, light and dark, inline SVG charts: budget vs actual bars, net income waterfall, forecast fan with backtest error |

CSV and xlsx text cells that start with `=`, `+`, `-`, `@`, tab or carriage return are prefixed with `'` unless
they are plain numbers (formula-injection guard). Outputs name input files by base name only, never a full path.

## The math

**Signs.** Everything is in natural amounts: revenue and costs are both positive in a normal month. A
debit-positive export is flipped for income accounts on the way in.
`variance = actual - budget`. `favorable variance = variance x s`, where `s = +1` for revenue and other income and
`s = -1` for COGS, opex and other expense. Gross profit, operating income and net income are income-like. The
favorable variances of all accounts add up exactly to the net income variance, which is what the waterfall draws.

**Materiality.** `pct = |variance| / |budget| x 100`. A line is material when `|variance| >= abs` AND
`pct >= pct_threshold` (or either, with `mode = "or"`). With a zero budget the percent is undefined and only the
dollar test applies. Thresholds are per rollup group.

**Flex budget** (any line with drivers), per month then summed over the period:

```
flexed budget = budget x actual units / budget units          (budget rate x actual units)
volume effect = flexed budget - budget                        rounded to cents
rate effect   = actual - flexed budget                        takes the cent residual, so volume + rate = variance
```

For revenue lines the second effect is labelled price. Zero budget units means no budget rate: flexed = budget.

**Price-volume-mix** (two or more revenue lines with units in one group). With budget price `P_b,i = B_i / Ub_i`,
budget average price `Pbar = sum B / sum Ub`, and totals `Ua`, `Ub`:

```
volume = (Ua - Ub) x Pbar
mix    = sum_i (Ua_i - Ub_i x Ua / Ub) x P_b,i      = sum_i (mix share_a,i - mix share_b,i) x Ua x P_b,i
price  = variance - volume - mix                    = sum_i (P_a,i - P_b,i) x Ua_i, plus the cent residual
```

Worked example (also a test): X budget 100 units at 10, actual 120 at 11; Y budget 100 at 20, actual 60 at 21.
Variance -420 = volume -300 + mix -300 + price 180.

**Forecast methods** (`y_t` monthly actuals, `m = 12`, `h` steps ahead):

```
naive           yhat_{T+h} = y_T
run rate        yhat_{T+h} = mean(y_{T-2}, y_{T-1}, y_T)
seasonal naive  yhat_{T+h} = y_{T+h-m*ceil(h/m)}
SES             l_t = a y_t + (1-a) l_{t-1},  l_0 = y_0;  yhat_{T+h} = l_T
Holt-Winters    l_t = a (y_t - s_{t-m}) + (1-a)(l_{t-1} + b_{t-1})
(additive)      b_t = B (l_t - l_{t-1}) + (1-B) b_{t-1}
                s_t = g (y_t - l_t) + (1-g) s_{t-m}
                yhat_{T+h} = l_T + h b_T + s_{T+h-m*ceil(h/m)}
```

Holt-Winters starts from the first two seasons (`l` = mean of season 1, `b` = (mean of season 2 - mean of
season 1) / m, `s_i = y_i - l`) and needs `2m` points. Smoothing parameters come from a small grid, minimising
one-step-ahead in-sample squared error. All of it is implemented here; a hand-computed 6-point example is a test.

**Selection.** The last `holdout` months are held out. Each method with enough history forecasts them from the
months before; the score is MAE. The winner must have a strictly lower MAE than naive, otherwise naive is used
and the report says "nothing beat naive". `MASE = MAE / mean|y_t - y_{t-m}|` over the training months (lag 1 when
there is less than a season). The chosen method is then refit on all history and forecasts the rest of the
fiscal year. Year-end outlook = YTD actual + forecast; totals are sums of account forecasts.

**Fan.** `point +/- 1.2816 x RMSE_holdout x sqrt(h)`. A heuristic 80% band that assumes roughly normal errors
growing like a random walk; it is not a calibrated interval. Total lines combine account bands assuming
independent errors.

**Money and rounding.** Amounts are `Decimal` end to end. Floats exist only inside the forecasting module and
come back via `repr` and `ROUND_HALF_UP` to cents (`2.675 -> 2.68`). Percentages are rounded half-up to 0.1.

## Commentary drafts

For every account or group with a material month variance, fixed rules write a sentence from the numbers,
for example:

> DRAFT: Shipping and fulfillment was $8,237 (54.0%) over budget in June 2026, unfavorable. Driven by Demo
> Parcel Service ($12,062 across 1 entry vs a $7,067 three-month average) and Placeholder Freight (...). Flex
> split, units shipped: 6,655 actual vs 4,751 budgeted; volume effect $6,109, rate effect $2,128. Year to date
> the line is $6,873 unfavorable.

Contributors are the vendors (or descriptions) whose spend moved most against their own trailing three-month
average in the direction of the variance. Groups name their contributing accounts and, for revenue groups with
units, the price-volume-mix split. No language model is involved. Every sentence starts with `DRAFT` because a
vendor jump is a lead, not a cause: someone who knows the business has to edit it.

## Evaluation (synthetic data, seeds 1 to 3)

`budget-var eval` (output in [`docs/eval.md`](docs/eval.md)). The generator builds 36 months per company:
seasonal lines, trends, a January rent step, two products with units and prices, per-unit COGS and shipping,
salaries per head, trade-show and professional-fee spikes, injected 2026 shocks (some large, some deliberately
under the thresholds), a carrier rate rise the budget missed, an early hire, and a miscoded account (7450) that
no rule maps.

**Forecast.** The last 6 months of 2026 are an outer test the tool never sees; it picks a method from its own
inner holdout on the first 30 months. Mean MASE (lower is better):

| series type | n | naive | run_rate | seasonal_naive | ses | holt_winters | selected | selected beat naive |
|---|---|---|---|---|---|---|---|---|
| seasonal | 9 | 3.16 | 2.88 | 1.47 | 3.03 | 1.13 | 1.09 | 9/9 |
| trend | 9 | 0.88 | 1.12 | 1.53 | 1.00 | 1.23 | 1.08 | 2/9 |
| flat | 9 | 1.38 | 0.95 | 1.11 | 0.85 | 1.10 | 1.04 | 5/9 |
| spiky | 6 | 3.04 | 3.51 | 4.30 | 5.43 | 4.42 | 5.13 | 2/6 |
| driver | 21 | 1.82 | 1.76 | 1.31 | 1.77 | 0.59 | 0.59 | 21/21 |

Reading it honestly: selection helps a lot on seasonal and driver-based lines, where Holt-Winters wins. On
trend lines naive is the best single method and the tool's pick is worse on average (1.08 vs 0.88). On spiky
lines (event months) every method is poor and the pick is worse than naive (5.13 vs 3.04): a 6-month inner
holdout cannot tell whether a spike will recur. The per-account backtest table in every report shows this
per line, including when nothing beat naive.

**Variance flags** (account x month, January to September 2026, through the full CSV pipeline), against
ground truth = the generator's noise-free deviation from budget run through the same materiality rules:

| seed | truth | flagged | TP | FP | FN | precision | recall | unmapped account found |
|---|---|---|---|---|---|---|---|---|
| 1 | 27 | 26 | 26 | 0 | 1 | 1.00 | 0.96 | yes |
| 2 | 25 | 24 | 23 | 1 | 2 | 0.96 | 0.92 | yes |
| 3 | 24 | 24 | 24 | 0 | 0 | 1.00 | 1.00 | yes |

The misses are shipping months where noise in units pulled a borderline carrier-rate variance under the
threshold, and one travel month where noise alone crossed it. Because truth and flags share the threshold logic,
this mostly checks the pipeline (parsing, mapping, signs, periods) rather than the choice of thresholds.

## Limits

- Monthly granularity only; no weekly or daily budgets, no multi-currency, no intercompany eliminations.
- P&L only. Balance-sheet accounts in a trial balance must be mapped to `@ignore` or they appear as unmapped.
- One fiscal year at a time; the budget is matched month by month, with no reforecast versions or budget
  revisions.
- Commentary attributes variances to vendors whose spend moved, which is correlation within the ledger. It
  cannot see accruals, reclasses or timing unless the GL descriptions say so. Trial-balance input has no
  line detail, so drafts say so instead of naming drivers.
- Forecasts are univariate per account; they do not use the driver data, and totals are sums of account
  forecasts. Holt-Winters needs 24 months; shorter histories fall back to simpler methods or naive.
- The fan is a heuristic band, not a calibrated prediction interval.
- Price-volume-mix needs positive budget units for every product in the group; otherwise it is skipped with
  a note.
- All evaluation data is synthetic and written by the same author as the tool (see the note at the top).

## Development

```bash
pip install -e ".[dev]"
python -m ruff check .
python -m pytest -q
```

Tests write only to pytest's `tmp_path`. They cover sign conventions per account type, both-thresholds
materiality (and `or`, zero budget, group overrides), flex and price-volume-mix arithmetic with hand examples,
Holt-Winters and SES against hand-computed values, backtest selection (including "nothing beats naive"),
mapping order and the unmapped report, trial balance vs GL equivalence, xlsx formatting, the CSV guard, the
self-contained HTML report, and the CLI end to end. CI runs ruff and pytest on Ubuntu and Windows with
Python 3.11 and 3.14.

## Related projects

- [cost-alloc](https://github.com/chasebuilds/cost-alloc): cloud cost allocation and showback from billing exports
- [loan-amort](https://github.com/chasebuilds/loan-amort): loan amortization schedules and covenant tests
- [grant-track](https://github.com/chasebuilds/grant-track): grant and restricted fund tracker for nonprofits

## License

MIT, see [LICENSE](LICENSE).
