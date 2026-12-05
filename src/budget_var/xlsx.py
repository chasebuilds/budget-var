"""xlsx variance pack (needs the optional openpyxl extra)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from . import export, periods
from .pack import Pack
from .variance import SCOPE_LABELS, SCOPES

MONEY = "#,##0.00;[Red]-#,##0.00"
PCT = '0.0"%";[Red]-0.0"%"'
UNITS = "#,##0"
MAT_UNFAV, MAT_FAV = "MATERIAL UNFAV", "MATERIAL FAV"


def _require():
    try:
        import openpyxl  # noqa: F401
    except ImportError as exc:
        raise SystemExit("xlsx output needs openpyxl: pip install 'budget-var[xlsx]'") from exc


def _set(ws, row: int, col: int, value: object, fmt: str | None = None):
    cell = ws.cell(row=row, column=col)
    cell.value = export.guard(value) if isinstance(value, str) else value
    if fmt and isinstance(value, int | float | Decimal):
        cell.number_format = fmt
    return cell


def _table(ws, rows: list[dict], start_row: int = 1, formats: dict[str, str] | None = None) -> int:
    from openpyxl.styles import Font, PatternFill

    formats = formats or {}
    if not rows:
        ws.cell(row=start_row, column=1, value="(none)")
        return start_row + 1
    headers = list(rows[0])
    head_fill = PatternFill("solid", fgColor="2A2019")
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row=start_row, column=j, value=h.replace("_", " "))
        c.font = Font(bold=True, color="FBF5EE")
        c.fill = head_fill
    for i, row in enumerate(rows, start=start_row + 1):
        for j, h in enumerate(headers, start=1):
            value = row.get(h)
            fmt = formats.get(h) or (MONEY if isinstance(value, Decimal) else None)
            _set(ws, i, j, value, fmt)
    for j, h in enumerate(headers, start=1):
        width = max([len(h)] + [len(str(r.get(h) or "")) for r in rows[:200]])
        ws.column_dimensions[ws.cell(row=1, column=j).column_letter].width = min(max(10, width + 2), 60)
    return start_row + len(rows) + 1


def _flag(cmp_) -> str:
    if cmp_.status == "flat":
        return ""
    short = "fav" if cmp_.status == "favorable" else "unfav"
    return (MAT_FAV if short == "fav" else MAT_UNFAV) if cmp_.material else short


def write_xlsx(pack: Pack, path: Path) -> Path:
    _require()
    from openpyxl import Workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    red = PatternFill("solid", fgColor="F6C9BE")
    green = PatternFill("solid", fgColor="C6EBDD")
    bold = Font(bold=True)

    # Summary
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = f"{pack.company}: budget vs actual, {periods.label(pack.as_of)}"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "Natural signs: revenue and costs positive. Variance = actual - budget."
    r = 4
    for k, v in pack.inputs.items():
        _set(ws, r, 1, f"input: {k}")
        _set(ws, r, 2, v)
        r += 1
    r += 1
    head = ["Line"] + [f"{SCOPE_LABELS[s]} {x}" for s in ("month", "ytd") for x in ("actual", "budget", "variance")]
    for j, h in enumerate(head, start=1):
        ws.cell(row=r, column=j, value=h).font = bold
    r += 1
    for line in pack.lines:
        if line.level not in {"section", "subtotal"}:
            continue
        _set(ws, r, 1, line.label)
        j = 2
        for s in ("month", "ytd"):
            c = line.scopes[s]
            for v in (c.actual, c.budget, c.variance):
                _set(ws, r, j, v, MONEY)
                j += 1
        r += 1
    r += 1
    material = sum(1 for ln in pack.lines if ln.level == "account" and ln.scopes["month"].material)
    _set(ws, r, 1, "Material account variances this month")
    _set(ws, r, 2, material)
    _set(ws, r + 1, 1, "Unmapped GL accounts")
    _set(ws, r + 2, 1, "Unmapped total (as exported)")
    _set(ws, r + 1, 2, len(pack.actuals.unmapped))
    _set(ws, r + 2, 2, sum((u.total for u in pack.actuals.unmapped), Decimal(0)), MONEY)
    r += 4
    for w in pack.warnings:
        _set(ws, r, 1, f"warning: {w}")
        r += 1
    ws.column_dimensions["A"].width = 44
    for col in range(2, 8):
        ws.column_dimensions[get_column_letter(col)].width = 16

    # P&L vs budget
    ws = wb.create_sheet("P&L vs Budget")
    ws["A1"] = f"P&L vs budget, {periods.label(pack.as_of)}"
    ws["A1"].font = Font(bold=True, size=13)
    ws.cell(row=2, column=1, value="Line").font = bold
    sub = ["Actual", "Budget", "Variance", "Var %", "Flag"]
    for k, scope in enumerate(SCOPES):
        c0 = 2 + k * len(sub)
        ws.cell(row=2, column=c0, value=SCOPE_LABELS[scope]).font = bold
        for i, h in enumerate(sub):
            ws.cell(row=3, column=c0 + i, value=h).font = bold
    first = 4
    for i, line in enumerate(pack.lines):
        row = first + i
        cell = _set(ws, row, 1, line.label)
        if line.level != "account":
            cell.font = bold
        else:
            cell.alignment = Alignment(indent=1)
        for k, scope in enumerate(SCOPES):
            c = line.scopes[scope]
            c0 = 2 + k * len(sub)
            _set(ws, row, c0, c.actual, MONEY)
            _set(ws, row, c0 + 1, c.budget, MONEY)
            _set(ws, row, c0 + 2, c.variance, MONEY)
            if c.pct is not None:
                _set(ws, row, c0 + 3, c.pct, PCT)
            _set(ws, row, c0 + 4, _flag(c))
    last = first + len(pack.lines) - 1
    for k in range(len(SCOPES)):
        c0 = 2 + k * len(sub)
        flag_col = get_column_letter(c0 + 4)
        target = f"{get_column_letter(c0 + 2)}{first}:{get_column_letter(c0 + 3)}{last}"
        ws.conditional_formatting.add(target, FormulaRule(formula=[f'${flag_col}{first}="{MAT_UNFAV}"'], fill=red))
        ws.conditional_formatting.add(target, FormulaRule(formula=[f'${flag_col}{first}="{MAT_FAV}"'], fill=green))
    ws.freeze_panes = "B4"
    ws.column_dimensions["A"].width = 40
    for col in range(2, 2 + len(SCOPES) * len(sub)):
        ws.column_dimensions[get_column_letter(col)].width = 15

    units = {"budget_units": UNITS, "actual_units": UNITS}
    ws = wb.create_sheet("Commentary")
    _table(ws, export.comment_rows(pack))
    ws.column_dimensions["F"].width = 120
    for row in ws.iter_rows(min_row=2, min_col=6, max_col=6):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws = wb.create_sheet("Flex and PVM")
    end = _table(ws, export.flex_rows(pack), 1, units)
    if pack.result.pvm:
        _table(ws, export.pvm_rows(pack), end + 2, units)
    ws = wb.create_sheet("Detail")
    _table(ws, export.detail_rows(pack))
    ws = wb.create_sheet("Forecast")
    end = _table(ws, export.backtest_rows(pack))
    _table(ws, export.forecast_rows(pack), end + 2)
    ws = wb.create_sheet("Outlook")
    _table(ws, export.outlook_rows(pack))
    ws = wb.create_sheet("Unmapped")
    _table(ws, export.unmapped_rows(pack))
    for ws in wb.worksheets[2:]:
        ws.freeze_panes = "A2"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
