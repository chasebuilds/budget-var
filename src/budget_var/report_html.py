"""Self-contained HTML report: frosted-glass look, light and dark, inline SVG charts, no external requests."""

from __future__ import annotations

import html
from decimal import Decimal
from pathlib import Path

from . import periods
from .money import ZERO, fmt_money, from_float
from .pack import Pack
from .variance import SCOPE_LABELS, SCOPES, PLLine


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def money(value: Decimal | None) -> str:
    return "" if value is None else fmt_money(value)


def pct(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{value}%"


def pill(status: str, material: bool) -> str:
    if status == "flat":
        return '<span class="pill flat">on budget</span>'
    cls = "good" if status == "favorable" else "bad"
    word = "fav" if status == "favorable" else "unfav"
    return f'<span class="pill {cls}">{"material " if material else ""}{word}</span>' if material else \
        f'<span class="pill flat">{word}</span>'


def _report_items(pack: Pack) -> list[PLLine]:
    """Groups, plus accounts that sit alone in their group: each account counted once."""
    grouped = {ln.group for ln in pack.lines if ln.level == "group"}
    return [ln for ln in pack.lines
            if ln.level == "group" or (ln.level == "account" and ln.group not in grouped)]


def _short(label: str, n: int = 26) -> str:
    text = label.split(" ", 1)[1] if label[:1].isdigit() and " " in label else label
    return text if len(text) <= n else text[: n - 1] + "."


# ---------- SVG charts ----------

def svg_budget_vs_actual(pack: Pack, scope: str) -> str:
    items = _report_items(pack)
    if not items:
        return "<p>No lines.</p>"
    top = max(max(abs(i.scopes[scope].actual), abs(i.scopes[scope].budget)) for i in items) or Decimal(1)
    left, width, row = 190, 560, 30
    height = row * len(items) + 30
    parts = [f'<div class="chartwrap"><svg class="chart" viewBox="0 0 {left + width + 90} {height}" role="img" '
             f'aria-label="Budget versus actual by line, {SCOPE_LABELS[scope].lower()}">']
    for i, item in enumerate(items):
        c = item.scopes[scope]
        y = 10 + i * row
        aw = float(abs(c.actual) / top) * width
        bx = left + float(abs(c.budget) / top) * width
        cls = "fav" if c.status == "favorable" else ("unfav" if c.status == "unfavorable" else "flat")
        tip = (f"<span class='t'>{esc(item.label)}</span><div class='r'><span>Actual</span><span class='v'>{money(c.actual)}</span></div>"
               f"<div class='r'><span>Budget</span><span class='v'>{money(c.budget)}</span></div><hr>"
               f"<div class='r'><span>Variance</span><span class='v'>{money(c.variance)} ({pct(c.pct)})</span></div>"
               f"{'Material: clears both thresholds.' if c.material else 'Below the materiality thresholds.'}")
        parts.append(f'<g class="hit" data-tt="{esc(tip)}" tabindex="0">'
                     f'<rect class="rowbg" x="0" y="{y - 4}" width="{left + width + 90}" height="{row}" rx="6"/>'
                     f'<text class="lbl" x="{left - 10}" y="{y + 15}" text-anchor="end">{esc(_short(item.label))}</text>'
                     f'<rect class="track" x="{left}" y="{y + 9}" width="{width}" height="4" rx="2"/>'
                     f'<rect class="bar {cls}{" mat" if c.material else ""}" x="{left}" y="{y + 4}" width="{aw:.1f}" height="14" rx="3"/>'
                     f'<rect class="tick" x="{bx - 1.5:.1f}" y="{y}" width="3" height="22" rx="1.5"/>'
                     f'<text class="val" x="{left + width + 8}" y="{y + 15}">{pct(c.pct) if c.pct is not None else ""}</text></g>')
    parts.append("</svg></div>")
    return "".join(parts)


def svg_waterfall(pack: Pack, scope: str, max_bars: int = 8) -> str:
    ni = pack.result.line("net_income").scopes[scope]
    steps = [(ln.label, ln.scopes[scope].favorable_variance, ln) for ln in _report_items(pack)]
    steps = [s for s in steps if s[1] != 0]
    steps.sort(key=lambda s: -abs(s[1]))
    if len(steps) > max_bars:
        rest = sum((s[1] for s in steps[max_bars:]), ZERO)
        steps = steps[:max_bars] + [("All other lines", rest, None)]
    bars = [("Budget net income", ZERO, ni.budget, "total")]
    level = ni.budget
    for label, fv, _ in steps:
        bars.append((label, level, level + fv, "fav" if fv > 0 else "unfav"))
        level += fv
    bars.append(("Actual net income", ZERO, ni.actual, "total"))
    lo = min(min(b[1], b[2]) for b in bars + [("", ZERO, ZERO, "")])
    hi = max(max(b[1], b[2]) for b in bars + [("", ZERO, ZERO, "")])
    span = float(hi - lo) or 1.0
    col, top, plot_h = 74, 20, 230
    width = col * len(bars) + 110
    y = lambda v: top + (float(hi - v) / span) * plot_h  # noqa: E731
    parts = [f'<div class="chartwrap"><svg class="chart" viewBox="0 0 {width} {top + plot_h + 70}" role="img" '
             f'aria-label="Net income bridge from budget to actual, {SCOPE_LABELS[scope].lower()}">',
             f'<line class="zero" x1="20" x2="{width - 10}" y1="{y(ZERO):.1f}" y2="{y(ZERO):.1f}"/>']
    prev_end = None
    for i, (label, a, b, kind) in enumerate(bars):
        x = 30 + i * col
        y1, y2 = sorted((y(a), y(b)))
        h = max(y2 - y1, 1.5)
        delta = b - a
        tip = (f"<span class='t'>{esc(label)}</span>"
               + (f"<div class='r'><span>Level</span><span class='v'>{money(b)}</span></div>" if kind == "total" else
                  f"<div class='r'><span>Effect on net income</span><span class='v'>{money(delta)}</span></div>"
                  f"<div class='r'><span>Running total</span><span class='v'>{money(b)}</span></div>"))
        if prev_end is not None:
            parts.append(f'<line class="conn" x1="{x - col + 52}" x2="{x}" y1="{prev_end:.1f}" y2="{prev_end:.1f}"/>')
        parts.append(f'<g class="hit" data-tt="{esc(tip)}" tabindex="0"><rect class="wf {kind}" x="{x}" y="{y1:.1f}" '
                     f'width="52" height="{h:.1f}" rx="4"/>'
                     f'<text class="val" x="{x + 26}" y="{y1 - 5:.1f}" text-anchor="middle">'
                     f'{money(b if kind == "total" else delta)}</text>'
                     f'<text class="lbl small" transform="translate({x + 26},{top + plot_h + 14}) rotate(28)">'
                     f'{esc(_short(label, 20))}</text></g>')
        prev_end = y(b)
    parts.append("</svg></div>")
    return "".join(parts)


def svg_fan(pack: Pack, key: str, show_months: int = 24) -> str:
    fc = pack.forecasts[key]
    hist_m, hist_y = fc.months[-show_months:], fc.history[-show_months:]
    fut = fc.future_months
    allm = hist_m + fut
    budget = {m: float(pack.budget.get((key, m), ZERO)) for m in periods.fy_months(pack.as_of, pack.cfg.fy_start_month)}
    bt_pred = []
    if fc.backtest:
        hold = fc.backtest.holdout
        bt_pred = [a - e for a, e in zip(fc.history[-hold:], fc.backtest.errors, strict=True)]
    values = hist_y + fc.lower + fc.upper + list(budget.values()) + bt_pred
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.08 or 1.0
    lo, hi = lo - pad, hi + pad
    w, h, left, top = 760, 300, 64, 16
    pw, ph = w - left - 16, h - top - 40
    n = max(len(allm) - 1, 1)
    X = lambda i: left + pw * i / n  # noqa: E731
    Y = lambda v: top + ph * (hi - v) / (hi - lo)  # noqa: E731
    idx = {m: i for i, m in enumerate(allm)}
    parts = [f'<div class="chartwrap"><svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="Forecast fan for {esc(key)}">']
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        parts.append(f'<line class="grid" x1="{left}" x2="{w - 16}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>'
                     f'<text class="axis" x="{left - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{fmt_money(Decimal(int(v)))}</text>')
    for i, m in enumerate(allm):
        if periods.split(m)[1] in (1, 4, 7, 10):
            parts.append(f'<text class="axis" x="{X(i):.1f}" y="{h - 14}" text-anchor="middle">{periods.short_label(m)}</text>')
    if hist_m:
        xa = X(len(hist_m) - 1)
        parts.append(f'<line class="now" x1="{xa:.1f}" x2="{xa:.1f}" y1="{top}" y2="{top + ph}"/>'
                     f'<text class="axis" x="{xa + 4:.1f}" y="{top + 10}">as of {periods.short_label(pack.as_of)}</text>')
    if fut:
        start = len(hist_m) - 1
        up = [(X(start), Y(hist_y[-1]))] + [(X(start + 1 + i), Y(v)) for i, v in enumerate(fc.upper)]
        dn = [(X(start), Y(hist_y[-1]))] + [(X(start + 1 + i), Y(v)) for i, v in enumerate(fc.lower)]
        poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in up + dn[::-1])
        parts.append(f'<polygon class="band" points="{poly}"/>')
        line = " ".join(f"{x:.1f},{y:.1f}" for x, y in [(X(start), Y(hist_y[-1]))] +
                        [(X(start + 1 + i), Y(v)) for i, v in enumerate(fc.point)])
        parts.append(f'<polyline class="fcst" points="{line}"/>')
    parts.append('<polyline class="hist" points="' +
                 " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(hist_y)) + '"/>')
    if bt_pred and len(hist_m) >= len(bt_pred):
        off = len(hist_m) - len(bt_pred)
        parts.append('<polyline class="bt" points="' +
                     " ".join(f"{X(off + i):.1f},{Y(v):.1f}" for i, v in enumerate(bt_pred)) + '"/>')
    for m, v in budget.items():
        if m in idx:
            cx, cy = X(idx[m]), Y(v)
            tip = f"<span class='t'>Budget {periods.label(m)}</span>{fmt_money(Decimal(int(round(v))))}"
            parts.append(f'<rect class="bud hit" data-tt="{esc(tip)}" tabindex="0" x="{cx - 4:.1f}" y="{cy - 4:.1f}" '
                         f'width="8" height="8" transform="rotate(45 {cx:.1f} {cy:.1f})"/>')
    for i, m in enumerate(fut):
        tip = (f"<span class='t'>{periods.label(m)} forecast</span>"
               f"<div class='r'><span>Point</span><span class='v'>{money(from_float(fc.point[i]))}</span></div>"
               f"<div class='r'><span>80% band</span><span class='v'>{money(from_float(fc.lower[i]))} to "
               f"{money(from_float(fc.upper[i]))}</span></div>")
        parts.append(f'<circle class="dot hit" data-tt="{esc(tip)}" tabindex="0" cx="{X(len(hist_m) + i):.1f}" '
                     f'cy="{Y(fc.point[i]):.1f}" r="4"/>')
    parts.append("</svg></div>")
    return "".join(parts)


# ---------- views ----------

def _tile(label: str, big: str, note: str, kind: str = "", tip: str = "") -> str:
    info = f' <span class="i" data-tip="{tip}" tabindex="0" aria-label="What does this mean?">?</span>' if tip else ""
    return (f'<div class="card lift tile {kind}"><span class="lbl">{esc(label)}{info}</span>'
            f'<span class="big num">{big}</span>{note}</div>')


def view_overview(pack: Pack) -> str:
    rev = pack.result.line("section:revenue").scopes if any(ln.key == "section:revenue" for ln in pack.lines) else None
    ni = pack.result.line("net_income").scopes
    material = [ln for ln in pack.lines if ln.level == "account" and ln.scopes["month"].material]
    unfav = sum(1 for ln in material if ln.scopes["month"].status == "unfavorable")
    ni_out = next(o for o in pack.outlook if o.key == "net_income")
    unm = sum((u.total for u in pack.actuals.unmapped), ZERO)

    def vs(c):
        cls = "good" if c.status == "favorable" else ("bad" if c.status == "unfavorable" else "flat")
        return f'<span class="pill {cls}">{money(c.variance)} vs budget</span>'

    tiles = [
        _tile(f"Revenue, {periods.short_label(pack.as_of)}", money(rev["month"].actual), vs(rev["month"])) if rev else "",
        _tile("Net income, month", money(ni["month"].actual), vs(ni["month"]), "solid"),
        _tile("Net income, year to date", money(ni["ytd"].actual), vs(ni["ytd"])),
        _tile("Material variances", f'{len(material)}<small> lines</small>',
              f'<span class="pill {"bad" if unfav else "good"}">{unfav} unfavorable</span>', tip="material"),
    ]
    tiles2 = [
        _tile("Full-year net income outlook", money(ni_out.fy_outlook),
              f'<span class="pill {"good" if ni_out.favorable_variance >= 0 else "bad"}">{money(ni_out.variance)} vs FY budget</span>',
              tip="outlook"),
        _tile("Unmapped GL accounts", str(len(pack.actuals.unmapped)),
              f'<span class="pill {"warn" if pack.actuals.unmapped else "good"}">{money(unm)} left out</span>', tip="unmapped"),
    ]
    warn = "".join(f"<li>{esc(w)}</li>" for w in pack.warnings)
    return f"""<div class="head"><div><h1>{esc(pack.company)}: {periods.label(pack.as_of)}</h1>
  <p class="sub">Budget versus actual for the month, quarter to date and year to date, with a rolling forecast to year end. Variance is actual minus budget; colour follows whether it helps profit.</p></div>
  <span class="tag">as of {esc(pack.as_of)}</span></div>
<div class="tiles">{''.join(tiles)}</div>
<div class="tiles two">{''.join(tiles2)}</div>
<section class="card panel-card"><div class="row-head"><h2>Budget vs actual by line <span class="i" data-tip="bva" tabindex="0">?</span></h2>
  <div class="legend"><span><i class="sw" style="--c:var(--good)"></i>Favorable</span><span><i class="sw" style="--c:var(--me)"></i>Unfavorable</span><span><i class="tk"></i>Budget</span><span><i class="sw ring"></i>Material</span></div></div>
  {_scope_switch("bva")}
  {''.join(f'<div class="scoped" data-group="bva" data-scope="{s}"{"" if s == "month" else " hidden"}>{svg_budget_vs_actual(pack, s)}</div>' for s in SCOPES)}
  <p class="hint">Hover or tap a row. Percent at the right is variance over budget.</p></section>
{f'<section class="card panel-card solid-read"><h2>Check before sending</h2><ul class="steps">{warn}</ul></section>' if warn else ''}"""


def _scope_switch(group: str) -> str:
    return ('<div class="seg" role="group" aria-label="Period">' +
            "".join(f'<button type="button" data-group="{group}" data-scope="{s}"'
                    f' aria-pressed="{"true" if s == "month" else "false"}">{SCOPE_LABELS[s]}</button>'
                    for s in SCOPES) + "</div>")


def view_pl(pack: Pack) -> str:
    tables = []
    for s in SCOPES:
        rows = []
        for ln in pack.lines:
            c = ln.scopes[s]
            cls = {"account": "acct", "group": "grp", "section": "sec", "subtotal": "total"}[ln.level]
            rows.append(f'<tr class="{cls}{" mat-" + ("fav" if c.status == "favorable" else "unfav") if c.material else ""}">'
                        f'<td>{esc(ln.label)}</td><td class="n num">{money(c.actual)}</td><td class="n num">{money(c.budget)}</td>'
                        f'<td class="n num">{money(c.variance)}</td><td class="n num">{pct(c.pct)}</td><td>{pill(c.status, c.material)}</td></tr>')
        tables.append(f'<div class="scoped" data-group="pl" data-scope="{s}"{"" if s == "month" else " hidden"}>'
                      f'<div class="scroll"><table class="pl"><thead><tr><th>Line</th><th class="n">Actual</th><th class="n">Budget</th>'
                      f'<th class="n">Variance</th><th class="n">Var %</th><th>Flag <span class="i" data-tip="material" tabindex="0">?</span></th></tr></thead>'
                      f'<tbody>{"".join(rows)}</tbody></table></div><p class="hint">Months: {esc(", ".join(pack.result.scope_months[s]))}</p></div>')
    rules = sorted({(ln.group or "Default", ln.rule.pct, ln.rule.abs, ln.rule.mode) for ln in pack.lines if ln.level == "account"})
    rule_rows = "".join(f"<tr><td>{esc(g)}</td><td class='n num'>{p}%</td><td class='n num'>{money(a)}</td><td>{m.upper()}</td></tr>" for g, p, a, m in rules)
    return f"""<div class="head"><div><h1>P&amp;L vs budget</h1><p class="sub">Natural signs: revenue and costs are both positive. A cost over budget and revenue under budget are both unfavorable.</p></div>{_scope_switch("pl")}</div>
<section class="card panel-card solid-read">{''.join(tables)}</section>
<section class="card panel-card solid-read"><h2>Materiality by group <span class="i" data-tip="material" tabindex="0">?</span></h2><div class="scroll"><table><thead><tr><th>Group</th><th class="n">Percent</th><th class="n">Absolute</th><th>Rule</th></tr></thead><tbody>{rule_rows}</tbody></table></div></section>"""


def view_variances(pack: Pack) -> str:
    comments = "".join(
        f'<li class="card draft"><span class="pill {"good" if c.status == "favorable" else "bad"}">{esc(c.status)}</span> '
        f'<span class="dl">{esc(c.text)}</span></li>' for c in pack.comments) or "<li>No material variances this month.</li>"
    flex_rows = "".join(
        f"<tr><td>{esc(r.label)}</td><td>{esc(r.driver)}</td><td class='n num'>{r.budget_units:,.0f}</td><td class='n num'>{r.actual_units:,.0f}</td>"
        f"<td class='n num'>{money(r.budget)}</td><td class='n num'>{money(r.flexed_budget)}</td><td class='n num'>{money(r.actual)}</td>"
        f"<td class='n num'>{money(r.volume_effect)}</td><td class='n num'>{money(r.rate_effect)} <small>{r.effect_name}</small></td></tr>"
        for r in pack.result.flex if r.scope == "month")
    pvm_rows = "".join(
        f"<tr><td>{esc(r.group)}</td><td>{SCOPE_LABELS[r.scope]}</td><td class='n num'>{money(r.budget)}</td><td class='n num'>{money(r.actual)}</td>"
        f"<td class='n num'>{money(r.price_effect)}</td><td class='n num'>{money(r.volume_effect)}</td><td class='n num'>{money(r.mix_effect)}</td></tr>"
        for r in pack.result.pvm)
    return f"""<div class="head"><div><h1>Where the variance came from</h1><p class="sub">Net income bridge from budget to actual, then the drafted commentary for every material line.</p></div>{_scope_switch("wf")}</div>
<section class="card panel-card"><div class="row-head"><h2>Net income bridge <span class="i" data-tip="waterfall" tabindex="0">?</span></h2>
<div class="legend"><span><i class="sw" style="--c:var(--good)"></i>Helps profit</span><span><i class="sw" style="--c:var(--me)"></i>Hurts profit</span><span><i class="sw" style="--c:var(--solid)"></i>Total</span></div></div>
{''.join(f'<div class="scoped" data-group="wf" data-scope="{s}"{"" if s == "month" else " hidden"}>{svg_waterfall(pack, s)}</div>' for s in SCOPES)}</section>
<section class="card panel-card solid-read"><h2>Commentary drafts <span class="pill warn">drafts to edit</span> <span class="i" data-tip="drafts" tabindex="0">?</span></h2><ul class="drafts">{comments}</ul></section>
<section class="card panel-card solid-read"><h2>Flex budget, this month <span class="i" data-tip="flex" tabindex="0">?</span></h2><div class="scroll"><table><thead><tr><th>Line</th><th>Driver</th><th class="n">Budget units</th><th class="n">Actual units</th><th class="n">Budget</th><th class="n">Flexed</th><th class="n">Actual</th><th class="n">Volume</th><th class="n">Rate / price</th></tr></thead><tbody>{flex_rows or '<tr><td colspan="9">No driver data loaded.</td></tr>'}</tbody></table></div></section>
<section class="card panel-card solid-read"><h2>Price, volume, mix <span class="i" data-tip="pvm" tabindex="0">?</span></h2><div class="scroll"><table><thead><tr><th>Group</th><th>Period</th><th class="n">Budget</th><th class="n">Actual</th><th class="n">Price</th><th class="n">Volume</th><th class="n">Mix</th></tr></thead><tbody>{pvm_rows or '<tr><td colspan="7">Needs two or more revenue lines with units in one group.</td></tr>'}</tbody></table></div></section>"""


def view_forecast(pack: Pack) -> str:
    keys = list(pack.forecasts)
    if not keys:
        return "<h1>Forecast</h1><p>No account history.</p>"
    options = "".join(f'<option value="{esc(k)}">{esc(pack.result.line(k).label)}</option>' for k in keys)
    fans = []
    for i, k in enumerate(keys):
        fc = pack.forecasts[k]
        bt = fc.backtest
        if bt:
            verdict = ('<span class="pill good">beats naive</span>' if bt.beats_naive
                       else '<span class="pill warn">nothing beat naive, naive used</span>')
            stats = (f"<div class='kv'><span>Method</span><b>{esc(fc.method.replace('_', ' '))}</b></div>"
                     f"<div class='kv'><span>Holdout MAE</span><b class='num'>{money(from_float(bt.winner_mae))}</b></div>"
                     f"<div class='kv'><span>Naive MAE</span><b class='num'>{money(from_float(bt.naive_mae))}</b></div>"
                     f"<div class='kv'><span>MASE</span><b class='num'>{'n/a' if bt.mase is None else f'{bt.mase:.2f}'}</b></div>"
                     f"<div class='kv'><span>Holdout</span><b class='num'>{bt.holdout} months</b></div>{verdict}")
        else:
            stats = "<p>History too short to backtest; naive used.</p>"
        fans.append(f'<div class="fan" data-key="{esc(k)}"{"" if i == 0 else " hidden"}><div class="fanrow">'
                    f'<div class="fanchart">{svg_fan(pack, k)}</div><div class="card stats">{stats}</div></div></div>')
    bt_rows = []
    for k in keys:
        bt = pack.forecasts[k].backtest
        if not bt:
            continue
        cells = "".join(f"<td class='n num'>{money(from_float(bt.scores[m])) if m in bt.scores else '-'}</td>"
                        for m in ("naive", "run_rate", "seasonal_naive", "ses", "holt_winters"))
        bt_rows.append(f"<tr><td>{esc(pack.result.line(k).label)}</td>{cells}<td>{esc(pack.forecasts[k].method.replace('_', ' '))}</td>"
                       f"<td class='n num'>{'n/a' if bt.mase is None else f'{bt.mase:.2f}'}</td>"
                       f"<td>{YES if bt.beats_naive else NO}</td></tr>")
    out_rows = "".join(
        f"<tr class='{ {'account': 'acct', 'group': 'grp', 'section': 'sec', 'subtotal': 'total'}[o.level] }'><td>{esc(o.label)}</td>"
        f"<td class='n num'>{money(o.ytd_actual)}</td><td class='n num'>{money(o.forecast_rest)}</td><td class='n num'>{money(o.fy_outlook)}</td>"
        f"<td class='n num'>{money(o.fy_budget)}</td><td class='n num'>{money(o.variance)}</td></tr>"
        for o in pack.outlook if o.level != "account")
    remaining = len(pack.future_months)
    return f"""<div class="head"><div><h1>Rolling forecast to year end</h1><p class="sub">{remaining} month(s) left in the fiscal year. Each account gets the method that did best on its last {pack.cfg.holdout} months, and only if it beat repeating the last month (naive).</p></div>
<label class="pick">Account <select id="fanpick">{options}</select></label></div>
<section class="card panel-card"><div class="row-head"><h2>Forecast fan <span class="i" data-tip="fan" tabindex="0">?</span></h2>
<div class="legend"><span><i class="sw" style="--c:var(--ink)"></i>Actual</span><span><i class="sw dash"></i>Forecast</span><span><i class="sw" style="--c:var(--me);opacity:.35"></i>80% band</span><span><i class="sw dot"></i>Backtest forecast</span><span><i class="sw dia"></i>Budget</span></div></div>
{''.join(fans)}</section>
<section class="card panel-card solid-read"><h2>Backtest, holdout MAE by method <span class="i" data-tip="mase" tabindex="0">?</span></h2><div class="scroll"><table><thead><tr><th>Account</th><th class="n">Naive</th><th class="n">Run rate</th><th class="n">Seasonal naive</th><th class="n">SES</th><th class="n">Holt-Winters</th><th>Chosen</th><th class="n">MASE</th><th>Beats naive</th></tr></thead><tbody>{''.join(bt_rows)}</tbody></table></div></section>
<section class="card panel-card solid-read"><h2>Full-year outlook <span class="i" data-tip="outlook" tabindex="0">?</span></h2><div class="scroll"><table><thead><tr><th>Line</th><th class="n">YTD actual</th><th class="n">Forecast rest</th><th class="n">FY outlook</th><th class="n">FY budget</th><th class="n">Outlook vs budget</th></tr></thead><tbody>{out_rows}</tbody></table></div></section>"""


YES, NO = '<span class="pill good">yes</span>', '<span class="pill warn">no</span>'


def view_unmapped(pack: Pack) -> str:
    rows = "".join(f"<tr><td class='num'>{esc(u.source_account)}</td><td>{esc(u.source_name)}</td><td class='n num'>{u.lines}</td>"
                   f"<td class='n num'>{money(u.total)}</td><td>{esc(u.first_month)} to {esc(u.last_month)}</td></tr>"
                   for u in pack.actuals.unmapped)
    mapped = "".join(f"<tr><td class='num'>{esc(src)}</td><td>{esc(dst)}</td></tr>"
                     for src, dst in sorted(pack.actuals.mapped_by.items()) if not dst.endswith("(chart)"))
    example = pack.actuals.unmapped[0].source_account if pack.actuals.unmapped else "7450"
    return f"""<div class="head"><div><h1>Unmapped accounts</h1><p class="sub">GL codes that are not in the chart and match no mapping rule. Their amounts are left out of every number in this report until a rule maps them.</p></div></div>
<section class="card panel-card solid-read"><div class="scroll"><table><thead><tr><th>Source code</th><th>Name in export</th><th class="n">Lines</th><th class="n">Total as exported</th><th>Months</th></tr></thead><tbody>{rows or '<tr><td colspan="5">Every GL account mapped.</td></tr>'}</tbody></table></div></section>
<div class="grid2">
<section class="card panel-card"><h2>Fix it with a rule</h2><p>Add to the TOML config, pointing at the right chart account:</p><pre>[[mapping]]
match = "exact"      # or "prefix" / "regex"
pattern = "{esc(example)}"
account = "6300"</pre><p class="hint">Order: chart code, exact, longest prefix, regex in file order. Target <code>@ignore</code> drops lines on purpose.</p></section>
<section class="card panel-card solid-read"><h2>Codes mapped by rules</h2><div class="scroll"><table><thead><tr><th>Source</th><th>Mapped to</th></tr></thead><tbody>{mapped or '<tr><td colspan="2">None: every code is a chart account.</td></tr>'}</tbody></table></div></section>
</div>"""


TIPS = {
    "who": "<span class='t'>Who this is for</span>Owners, bookkeepers and controllers reviewing the month against the plan.",
    "data": "<span class='t'>Where the numbers come from</span>The GL or trial balance export, budget, chart of accounts and driver files named in the footer. Nothing leaves this file.",
    "material": "<span class='t'>Material</span>A variance is material when it clears the percent threshold AND the dollar threshold for its group (configurable). With a zero budget only the dollar test applies.",
    "bva": "<span class='t'>Budget vs actual</span>Bar = actual, dark tick = budget. Green helps profit (revenue above or costs below budget), coral hurts it. A ring marks material lines.",
    "waterfall": "<span class='t'>Bridge</span>Starts at budgeted net income, adds each line's effect on profit, ends at actual net income. The steps add up exactly.",
    "drafts": "<span class='t'>Drafts</span>Written by fixed rules from the numbers and the GL lines, not by a language model. Check the cause before sending: a vendor jump is a lead, not a reason.",
    "flex": "<span class='t'>Flex budget</span>Flexed budget = budget rate x actual units. Volume effect = flexed - budget. Rate (or price) effect = actual - flexed. The two add to the variance.",
    "pvm": "<span class='t'>Price, volume, mix</span>Volume = unit change at the budget average price. Mix = shift between products at budget prices. Price = actual minus budget price, on actual units. They add to the variance.",
    "fan": "<span class='t'>Fan</span>The band is a rough 80% range: 1.28 x the backtest RMSE x the square root of months ahead. It is a heuristic, not a calibrated interval.",
    "mase": "<span class='t'>Backtest</span>Each method forecasts the last holdout months from the months before them. MAE = mean absolute error in dollars. MASE divides by the in-sample seasonal-naive error; below 1 beats that yardstick.",
    "outlook": "<span class='t'>Outlook</span>Year-to-date actual plus the forecast for the remaining months. Totals are sums of account forecasts.",
    "unmapped": "<span class='t'>Unmapped</span>GL codes with no chart account or mapping rule. Their amounts are excluded until mapped.",
}


CSS = """
:root{--wall:#cdb9a3;--wall-2:#e9ddcf;--wood:#6b4a33;--wood-2:#8a6447;--floor:#b89a80;--glow:#fff6e6;--leaf:#6f7f52;--sofa-1:#4a3a30;--sofa-2:#2c221c;--paper:#f7efe4;
--ink:#2a2019;--ink-2:rgba(42,32,25,.62);--ink-3:rgba(42,32,25,.38);--glass:rgba(255,250,244,.20);--glass-edge:rgba(255,255,255,.55);--card:rgba(255,252,248,.52);--card-hi:rgba(255,255,255,.78);--solidcard:rgba(255,252,248,.86);
--shadow:rgba(70,40,20,.22);--me:#e2583a;--good:#1f9a72;--good-bg:rgba(31,154,114,.14);--bad:#c8452c;--bad-bg:rgba(226,88,58,.14);--warn:#a8670f;--warn-bg:rgba(200,130,20,.15);
--solid:#2a2019;--solid-fg:#fbf5ee;--orb-hi:#fff;--orb-lo:#3f6532;
--f-ui:"Onest","Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;--f-num:"Geist Mono","Cascadia Mono",ui-monospace,"SFMono-Regular",Consolas,monospace;--r-lg:28px;--r-md:18px;--r-pill:999px}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--wall:#2a1f19;--wall-2:#3b2c22;--wood:#1d140e;--wood-2:#33241a;--floor:#241a14;--glow:#ffb867;--leaf:#2f3a24;--paper:#3a2c22;
--ink:#f6ece2;--ink-2:rgba(246,236,226,.66);--ink-3:rgba(246,236,226,.38);--glass:rgba(34,24,18,.32);--glass-edge:rgba(255,255,255,.14);--card:rgba(48,36,28,.55);--card-hi:rgba(70,54,42,.75);--solidcard:rgba(40,30,23,.9);
--shadow:rgba(0,0,0,.45);--me:#ff7a55;--good:#4fd1a1;--good-bg:rgba(79,209,161,.14);--bad:#ff8a6a;--bad-bg:rgba(255,122,85,.16);--warn:#f0b45a;--warn-bg:rgba(240,180,90,.15);--solid:#f6ece2;--solid-fg:#2a2019;color-scheme:dark}}
:root[data-theme="dark"]{--wall:#2a1f19;--wall-2:#3b2c22;--wood:#1d140e;--wood-2:#33241a;--floor:#241a14;--glow:#ffb867;--leaf:#2f3a24;--paper:#3a2c22;
--ink:#f6ece2;--ink-2:rgba(246,236,226,.66);--ink-3:rgba(246,236,226,.38);--glass:rgba(34,24,18,.32);--glass-edge:rgba(255,255,255,.14);--card:rgba(48,36,28,.55);--card-hi:rgba(70,54,42,.75);--solidcard:rgba(40,30,23,.9);
--shadow:rgba(0,0,0,.45);--me:#ff7a55;--good:#4fd1a1;--good-bg:rgba(79,209,161,.14);--bad:#ff8a6a;--bad-bg:rgba(255,122,85,.16);--warn:#f0b45a;--warn-bg:rgba(240,180,90,.15);--solid:#f6ece2;--solid-fg:#2a2019;color-scheme:dark}
*{box-sizing:border-box}html,body{min-height:100%;margin:0}
body{background:var(--wall);color:var(--ink);font-family:var(--f-ui);font-size:14px;line-height:1.5;-webkit-font-smoothing:antialiased}
.num{font-family:var(--f-num);font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.room{position:fixed;inset:0;z-index:0;overflow:hidden;background:radial-gradient(60% 50% at 78% 18%,var(--glow),transparent 70%),linear-gradient(180deg,var(--wall-2) 0%,var(--wall) 62%,var(--floor) 62.2%,var(--floor) 100%)}
.room i{position:absolute;display:block}
.room .panel{left:0;top:0;width:13%;height:70%;background:repeating-linear-gradient(90deg,var(--wood) 0 18px,var(--wood-2) 18px 22px)}
.room .shelf{right:6%;top:8%;width:30%;height:46%;border-radius:6px;background:linear-gradient(180deg,var(--wood-2),var(--wood));box-shadow:inset 0 -14px 0 rgba(0,0,0,.18)}
.room .poster{right:9%;top:11%;width:24%;height:34%;border-radius:4px;background:
 linear-gradient(0deg,var(--good) 0 46%,transparent 46%) 12% 100%/9% 80% no-repeat,
 linear-gradient(0deg,var(--me) 0 62%,transparent 62%) 30% 100%/9% 80% no-repeat,
 linear-gradient(0deg,var(--good) 0 38%,transparent 38%) 48% 100%/9% 80% no-repeat,
 linear-gradient(0deg,var(--me) 0 74%,transparent 74%) 66% 100%/9% 80% no-repeat,
 linear-gradient(0deg,var(--good) 0 55%,transparent 55%) 84% 100%/9% 80% no-repeat,
 linear-gradient(160deg,var(--paper),var(--wall-2));opacity:.85;box-shadow:0 0 0 6px var(--wood-2)}
.room .sofa{left:-4%;bottom:8%;width:34%;height:22%;border-radius:40px 40px 12px 12px;background:linear-gradient(180deg,var(--sofa-1),var(--sofa-2))}
.room .lamp{left:26%;top:18%;width:160px;height:160px;border-radius:50%;background:radial-gradient(circle,var(--glow) 0%,transparent 65%)}
.room .plant{right:2%;bottom:14%;width:120px;height:240px;border-radius:60px 60px 20px 20px;background:radial-gradient(ellipse at 50% 30%,var(--leaf),transparent 70%)}
.room .table{left:40%;bottom:4%;width:26%;height:9%;border-radius:50%;background:radial-gradient(ellipse,var(--wood-2),var(--wood) 70%,transparent 72%)}
.glass{background:var(--glass);-webkit-backdrop-filter:blur(26px) saturate(150%);backdrop-filter:blur(26px) saturate(150%);border:1px solid var(--glass-edge);box-shadow:inset 0 1px 0 var(--glass-edge),0 24px 60px -20px var(--shadow)}
.card{background:var(--card);border:1px solid var(--glass-edge);border-radius:var(--r-md);box-shadow:inset 0 1px 0 var(--glass-edge);transition:transform .25s cubic-bezier(.2,.8,.2,1),background .25s}
.card.lift:hover{transform:translateY(-4px);background:var(--card-hi)}
.card.solid-read{background:var(--solidcard)}
.app{position:relative;z-index:1;max-width:1180px;margin:0 auto;display:flex;flex-direction:column;gap:14px;padding-block:18px 110px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
.bar{display:flex;align-items:center;gap:12px;padding:7px 8px;border-radius:var(--r-pill)}
.who{display:flex;align-items:center;gap:10px;font-weight:600;font-size:13px;white-space:nowrap}
.who b{width:30px;height:30px;border-radius:50%;display:grid;place-items:center;background:var(--solid);color:var(--solid-fg);font-size:11px;letter-spacing:.04em}
.mid{flex:1;min-width:0;display:flex;align-items:center;gap:8px;max-width:440px;margin:0 auto;padding:7px 14px;border-radius:var(--r-pill);background:var(--card);font-size:13px;color:var(--ink-2);overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.mid .orb{flex:none;width:14px;height:14px;border-radius:50%;background:radial-gradient(circle at 35% 35%,var(--orb-hi),var(--me) 55%,var(--orb-lo))}
.chip{font-size:12px;padding:6px 12px;border-radius:var(--r-pill);background:var(--card);white-space:nowrap;color:var(--ink-2)}
.theme{font:inherit;font-size:12px;border:0;cursor:pointer;padding:6px 12px;border-radius:var(--r-pill);background:var(--solid);color:var(--solid-fg)}
.stage{border-radius:var(--r-lg);padding:clamp(18px,3vw,30px);min-height:60vh}
.head{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:12px;margin-bottom:6px}
h1{margin:0;font-size:clamp(22px,3.2vw,30px);font-weight:600;letter-spacing:-.025em;text-wrap:balance}
.sub{margin:4px 0 0;color:var(--ink-2);max-width:70ch}
.tag{font-family:var(--f-num);font-size:11px;padding:7px 12px;border-radius:var(--r-pill);background:var(--solid);color:var(--solid-fg);white-space:nowrap}
.view{animation:unfrost .45s cubic-bezier(.2,.8,.2,1) both;display:flex;flex-direction:column;gap:14px}
.view[hidden]{display:none}
@keyframes unfrost{from{filter:blur(14px);opacity:.25;transform:scale(.985)}to{filter:none;opacity:1;transform:none}}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}.tiles.two{grid-template-columns:repeat(2,minmax(0,1fr))}
.tile{padding:16px 18px;display:flex;flex-direction:column;gap:6px;min-width:0}
.tile .lbl{font-size:12px;color:var(--ink-2);display:flex;align-items:center;gap:6px}
.tile .big{font-size:28px;font-weight:500;overflow-wrap:anywhere}.tile .big small{font-size:15px;opacity:.5}
.tile.solid{background:var(--solid);color:var(--solid-fg);border-color:transparent}.tile.solid .lbl{color:inherit;opacity:.75}
.pill{display:inline-flex;align-items:center;gap:4px;font-size:11px;font-weight:600;padding:2px 8px;border-radius:var(--r-pill);width:fit-content;white-space:nowrap}
.pill.good{background:var(--good-bg);color:var(--good)}.pill.bad{background:var(--bad-bg);color:var(--bad)}.pill.warn{background:var(--warn-bg);color:var(--warn)}.pill.flat{background:var(--card);color:var(--ink-2)}
.tile.solid .pill.flat{color:inherit}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:14px}
.panel-card{padding:18px 20px;min-width:0}.panel-card h2{margin:0 0 10px;font-size:15px;font-weight:600;display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.panel-card p{margin:0 0 10px;max-width:70ch}
.row-head{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:8px}.row-head h2{margin:0}
.legend{display:flex;gap:14px;font-size:12px;color:var(--ink-2);flex-wrap:wrap}.legend span{display:inline-flex;align-items:center;gap:6px}
.legend .sw{width:14px;height:8px;border-radius:3px;background:var(--c)}.legend .tk{width:3px;height:12px;border-radius:1px;background:var(--ink)}
.legend .ring{background:transparent;outline:2px solid var(--ink);outline-offset:-1px}
.legend .dash{background:repeating-linear-gradient(90deg,var(--me) 0 4px,transparent 4px 6px);height:3px}
.legend .dot{background:repeating-linear-gradient(90deg,var(--ink-2) 0 2px,transparent 2px 4px);height:3px}
.legend .dia{width:8px;height:8px;transform:rotate(45deg);background:var(--warn)}
.seg{display:inline-flex;gap:2px;padding:3px;border-radius:var(--r-pill);background:var(--card)}
.seg button{font:inherit;font-size:12px;border:0;background:transparent;color:var(--ink-2);padding:6px 12px;border-radius:var(--r-pill);cursor:pointer}
.seg button[aria-pressed="true"]{background:var(--card-hi);color:var(--ink);box-shadow:0 4px 14px -6px var(--shadow)}
.chartwrap{overflow-x:auto}.chart{width:100%;min-width:560px;height:auto;display:block;overflow:visible}
.chart text{font-family:var(--f-ui);font-size:12px;fill:var(--ink)}.chart .val,.chart .axis{font-family:var(--f-num);font-size:11px;fill:var(--ink-2)}
.chart .lbl.small{font-size:11px}
.chart .rowbg{fill:transparent}.chart .hit:hover .rowbg,.chart .hit:focus-visible .rowbg{fill:var(--card)}
.chart .hit{outline:none;cursor:help}
.chart .track{fill:var(--ink-3);opacity:.25}.chart .tick{fill:var(--ink)}
.chart .bar.fav{fill:var(--good)}.chart .bar.unfav{fill:var(--me)}.chart .bar.flat{fill:var(--ink-3)}.chart .bar.mat{stroke:var(--ink);stroke-width:1.5}
.chart .wf.fav{fill:var(--good)}.chart .wf.unfav{fill:var(--me)}.chart .wf.total{fill:var(--solid)}
.chart .hit:hover .wf,.chart .hit:focus-visible .wf{opacity:.8}
.chart .zero{stroke:var(--ink-3);stroke-width:1}.chart .conn{stroke:var(--ink-3);stroke-dasharray:3 3}
.chart .grid{stroke:var(--ink-3);opacity:.35}.chart .now{stroke:var(--ink-2);stroke-dasharray:4 4}
.chart .band{fill:var(--me);opacity:.22}.chart .hist{fill:none;stroke:var(--ink);stroke-width:2}
.chart .fcst{fill:none;stroke:var(--me);stroke-width:2.2;stroke-dasharray:6 4}.chart .bt{fill:none;stroke:var(--ink-2);stroke-width:1.6;stroke-dasharray:2 3}
.chart .bud{fill:var(--warn)}.chart .dot{fill:var(--me)}
table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;font-weight:500;color:var(--ink-2);font-size:12px;padding:0 10px 10px;white-space:nowrap}
td{padding:8px 10px;border-top:1px solid var(--glass-edge);vertical-align:top}
tbody tr:hover td{background:var(--card)}
td.n,th.n{text-align:right;white-space:nowrap}
tr.acct td:first-child{padding-left:22px}tr.grp td{font-weight:600}tr.sec td{font-weight:600;border-top:2px solid var(--ink-3)}
tr.total td{font-weight:700;border-top:2px solid var(--ink-2)}
tr.mat-unfav td:nth-child(4){color:var(--bad);font-weight:600}tr.mat-fav td:nth-child(4){color:var(--good);font-weight:600}
.scroll{overflow-x:auto}.scroll table{min-width:520px}
.steps{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:6px}
.drafts{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:10px}
.drafts .draft{padding:12px 14px;display:flex;gap:10px;align-items:flex-start;flex-wrap:wrap}.drafts .dl{flex:1;min-width:240px}
.fanrow{display:grid;grid-template-columns:minmax(0,1fr) 220px;gap:14px;align-items:start}
.stats{padding:14px 16px;display:flex;flex-direction:column;gap:8px}.kv{display:flex;justify-content:space-between;gap:10px;font-size:13px}.kv span{color:var(--ink-2)}
.pick{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--ink-2)}
.pick select{font:inherit;color:var(--ink);background:var(--card-hi);border:1px solid var(--glass-edge);border-radius:var(--r-pill);padding:7px 12px;max-width:72vw}
pre{margin:0 0 10px;font:12px/1.55 var(--f-num);overflow-x:auto;padding:12px;border-radius:12px;background:var(--card)}
code{font-family:var(--f-num)}
.hint{font-size:11.5px;color:var(--ink-3);margin-top:10px}
.foot{font-size:11.5px;color:var(--ink-2);text-align:center;padding:4px 10px}
[data-tip],[data-tt]{cursor:help}
.i{flex:none;display:inline-grid;place-items:center;width:15px;height:15px;border-radius:50%;font-size:10px;font-weight:700;line-height:1;border:1px solid currentColor;opacity:.7;font-family:var(--f-ui)}
.i:hover,.i:focus-visible{opacity:1}
.tip{position:fixed;z-index:30;left:0;top:0;max-width:min(320px,calc(100vw - 24px));padding:11px 13px;border-radius:14px;background:var(--solid);color:var(--solid-fg);font-size:12.5px;line-height:1.5;box-shadow:0 14px 34px -10px var(--shadow);pointer-events:none;opacity:0;transform:translateY(4px);transition:opacity .15s,transform .15s}
.tip.on{opacity:1;transform:none}.tip .t{display:block;font-weight:600;margin-bottom:3px}.tip .r{display:flex;justify-content:space-between;gap:14px}.tip .v{font-family:var(--f-num)}.tip hr{border:0;border-top:1px solid currentColor;opacity:.2;margin:7px 0}
.dock{position:fixed;z-index:5;left:50%;transform:translateX(-50%);bottom:calc(16px + env(safe-area-inset-bottom,0px));display:flex;gap:4px;padding:6px;border-radius:var(--r-pill);max-width:calc(100vw - 24px);overflow-x:auto}
.dock button{font:inherit;font-size:13px;font-weight:500;color:var(--ink-2);background:transparent;border:0;padding:9px 15px;border-radius:var(--r-pill);cursor:pointer;transition:background .2s,color .2s;white-space:nowrap}
.dock button:hover{color:var(--ink)}.dock button[aria-current="page"]{background:var(--card-hi);color:var(--ink);box-shadow:0 4px 14px -6px var(--shadow)}
button:focus-visible,[tabindex]:focus-visible,select:focus-visible{outline:2px solid var(--me);outline-offset:2px}
@media (prefers-reduced-motion:reduce){.view{animation:none}.card,.tip{transition:none}}
@media (max-width:860px){.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}.bar .chip{display:none}.fanrow{grid-template-columns:1fr}}
@media (max-width:520px){.who span{display:none}.tile .big{font-size:22px}.tiles.two{grid-template-columns:1fr}.dock button{padding:9px 10px;font-size:12.5px}}
@media print{.room,.dock,.theme{display:none}.view[hidden]{display:flex}.glass{backdrop-filter:none;background:#fff}}
"""

JS = r"""
const tip=document.getElementById('tip');
function tipHTML(el){if(el.dataset.tt)return el.dataset.tt;return TIPS[el.dataset.tip]||''}
let tipFor=null;
function showTip(el){const h=tipHTML(el);if(!h)return hideTip();tipFor=el;tip.innerHTML=h;tip.classList.add('on');
 const r=el.getBoundingClientRect(),t=tip.getBoundingClientRect(),pad=12;
 let left=Math.max(pad,Math.min(r.left+r.width/2-t.width/2,innerWidth-t.width-pad));let top=r.top-t.height-10;
 if(top<pad)top=Math.min(r.bottom+10,innerHeight-t.height-pad);tip.style.left=left+'px';tip.style.top=Math.max(pad,top)+'px'}
function hideTip(){tipFor=null;tip.classList.remove('on')}
const SEL='[data-tip],[data-tt]';
document.addEventListener('pointerover',e=>{if(e.pointerType!=='mouse')return;const el=e.target.closest(SEL);if(el&&el!==tipFor)showTip(el);else if(!el&&tipFor)hideTip()});
document.addEventListener('click',e=>{const el=e.target.closest(SEL);if(el){el===tipFor&&e.pointerType!=='mouse'?hideTip():showTip(el)}else hideTip()});
document.addEventListener('focusin',e=>{const el=e.target.closest(SEL);if(el&&e.target===el)showTip(el)});
document.addEventListener('focusout',hideTip);document.addEventListener('keydown',e=>{if(e.key==='Escape')hideTip()});
addEventListener('scroll',hideTip,{passive:true});addEventListener('resize',hideTip);
document.querySelectorAll('.seg button').forEach(b=>b.addEventListener('click',()=>{const g=b.dataset.group;
 document.querySelectorAll(`.seg button[data-group="${g}"]`).forEach(x=>x.setAttribute('aria-pressed',x===b?'true':'false'));
 document.querySelectorAll(`.scoped[data-group="${g}"]`).forEach(x=>x.hidden=x.dataset.scope!==b.dataset.scope)}));
const pick=document.getElementById('fanpick');
if(pick)pick.addEventListener('change',()=>document.querySelectorAll('.fan').forEach(f=>f.hidden=f.dataset.key!==pick.value));
const views=[...document.querySelectorAll('.view')];
function show(name,keep){hideTip();if(!views.some(v=>v.id==='v-'+name))name=views[0].id.slice(2);
 views.forEach(v=>{v.hidden=v.id!=='v-'+name});
 document.querySelectorAll('.dock button').forEach(b=>b.dataset.view===name?b.setAttribute('aria-current','page'):b.removeAttribute('aria-current'));
 if(!keep){try{history.replaceState(null,'','#'+name)}catch(_){}scrollTo({top:0})}}
document.querySelectorAll('.dock button').forEach(b=>b.addEventListener('click',()=>show(b.dataset.view)));
addEventListener('hashchange',()=>show(location.hash.slice(1),true));show(location.hash.slice(1),true);
const tb=document.getElementById('theme');
tb.addEventListener('click',()=>{const root=document.documentElement;const dark=root.dataset.theme?root.dataset.theme==='dark':matchMedia('(prefers-color-scheme: dark)').matches;
 root.dataset.theme=dark?'light':'dark';tb.textContent=dark?'Dark':'Light';try{localStorage.setItem('bv-theme',root.dataset.theme)}catch(_){}});
try{const q=new URLSearchParams(location.search).get('theme');const s=q==='dark'||q==='light'?q:localStorage.getItem('bv-theme');if(s){document.documentElement.dataset.theme=s;tb.textContent=s==='dark'?'Light':'Dark'}}catch(_){}
"""


def render(pack: Pack) -> str:
    import json

    views = [("overview", "Overview", view_overview), ("pl", "P&amp;L", view_pl), ("variances", "Variances", view_variances),
             ("forecast", "Forecast", view_forecast), ("unmapped", "Unmapped", view_unmapped)]
    body = "".join(f'<section class="view" id="v-{vid}"{"" if i == 0 else " hidden"}>{fn(pack)}</section>'
                   for i, (vid, _, fn) in enumerate(views))
    dock = "".join(f'<button type="button" data-view="{vid}">{label}</button>' for vid, label, _ in views)
    initials = "".join(w[0] for w in pack.company.split()[:2]).upper() or "BV"
    inputs = ", ".join(f"{k}: {v}" for k, v in pack.inputs.items())
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Budget Variance Pack</title><style>{CSS}</style></head><body>
<div class="room" aria-hidden="true"><i class="panel"></i><i class="shelf"></i><i class="poster"></i><i class="lamp"></i><i class="sofa"></i><i class="plant"></i><i class="table"></i></div>
<div class="app">
<header class="bar glass"><div class="who" data-tip="who" tabindex="0"><b>{esc(initials)}</b><span>{esc(pack.company)}</span></div>
<div class="mid"><span class="orb" aria-hidden="true"></span>Variance pack, {periods.label(pack.as_of)}</div>
<span class="chip" data-tip="data" tabindex="0">{esc(pack.inputs.get("actuals", ""))}</span>
<button type="button" class="theme" id="theme" aria-label="Switch light or dark">Dark</button></header>
<main class="stage glass" id="stage">{body}</main>
<p class="foot">Generated by budget-var from {esc(inputs)}. Commentary is drafted by rules and must be edited before sending.</p>
</div>
<nav class="dock glass" aria-label="Views">{dock}</nav>
<div class="tip" id="tip" role="tooltip"></div>
<script>const TIPS={json.dumps(TIPS)};{JS}</script>
</body></html>
"""


def write_html(pack: Pack, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(pack), encoding="utf-8")
    return path
