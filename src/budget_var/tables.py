"""Read CSV or xlsx into header + row dicts, and resolve column names.

Column resolution: an explicit name from `[columns.<kind>]` in the TOML wins;
otherwise the header is normalised (lower case, punctuation to spaces) and
matched against a synonym list.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
from pathlib import Path

SYNONYMS: dict[str, dict[str, list[str]]] = {
    "gl": {
        "date": ["date", "posting date", "post date", "txn date", "transaction date", "gl date", "entry date",
                 "journal date", "period", "month"],
        "account": ["account", "account code", "account number", "account no", "acct", "acct no", "gl account",
                    "gl code", "account id", "nominal code"],
        "account_name": ["account name", "account description", "acct name", "gl account name"],
        "description": ["description", "memo", "narrative", "details", "line description", "reference",
                        "memo description"],
        "vendor": ["vendor", "payee", "supplier", "customer", "name", "counterparty", "contact", "vendor name"],
        "amount": ["amount", "net amount", "net", "value", "amount usd", "signed amount"],
        "debit": ["debit", "dr", "debit amount", "debits"],
        "credit": ["credit", "cr", "credit amount", "credits"],
    },
    "tb": {
        "account": ["account", "account code", "account number", "account no", "acct", "gl account", "account id"],
        "account_name": ["account name", "account description", "acct name", "name"],
        "month": ["period", "month", "date", "period end", "as of"],
        "amount": ["amount", "balance", "net", "net balance", "activity", "net activity", "ytd balance"],
        "debit": ["debit", "dr", "debit balance"],
        "credit": ["credit", "cr", "credit balance"],
    },
    "budget": {
        "account": ["account", "account code", "account number", "acct", "gl account", "account id"],
        "month": ["month", "period", "date"],
        "amount": ["amount", "budget", "budget amount", "plan", "value"],
    },
    "coa": {
        "account": ["account", "account code", "account number", "acct", "code", "account id"],
        "name": ["name", "account name", "description", "account description"],
        "type": ["type", "account type", "category", "class"],
        "group": ["group", "rollup", "rollup group", "line", "report group", "pl group"],
    },
    "drivers": {
        "account": ["account", "account code", "acct", "gl account"],
        "month": ["month", "period", "date"],
        "driver": ["driver", "driver name", "unit", "measure"],
        "budget_units": ["budget units", "budget", "plan units", "planned units", "budget driver"],
        "actual_units": ["actual units", "actual", "actuals", "actual driver"],
    },
}


class ColumnError(ValueError):
    pass


def norm(header: object) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(header).lower()).strip()


def _cell(value: object) -> object:
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def read_table(path: Path, sheet: str | None = None) -> tuple[list[str], list[dict[str, object]]]:
    """Return (headers, rows). Rows are dicts keyed by the original header text."""
    path = Path(path)
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        return _read_xlsx(path, sheet)
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        reader = csv.reader(fh, dialect)
        rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        raise ColumnError(f"{path.name} is empty")
    headers = [h.strip() for h in rows[0]]
    return headers, [dict(zip(headers, r, strict=False)) for r in rows[1:]]


def _read_xlsx(path: Path, sheet: str | None) -> tuple[list[str], list[dict[str, object]]]:
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise SystemExit("Reading .xlsx needs openpyxl: pip install 'budget-var[xlsx]'") from exc
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet else wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        headers: list[str] | None = None
        rows: list[dict[str, object]] = []
        for raw in it:
            if raw is None or all(v is None or str(v).strip() == "" for v in raw):
                continue
            if headers is None:
                headers = ["" if v is None else str(v).strip() for v in raw]
                continue
            rows.append({h: _cell(v) for h, v in zip(headers, raw, strict=False) if h})
    finally:
        wb.close()
    if headers is None:
        raise ColumnError(f"{path.name} is empty")
    return headers, rows


def resolve(headers: list[str], kind: str, overrides: dict[str, str] | None = None,
            required: tuple[str, ...] = ()) -> dict[str, str | None]:
    """Map logical field -> actual header (or None)."""
    overrides = overrides or {}
    by_norm = {norm(h): h for h in headers if h}
    out: dict[str, str | None] = {}
    taken: set[str] = set()
    for fld, synonyms in SYNONYMS[kind].items():
        chosen = None
        if fld in overrides:
            want = overrides[fld]
            chosen = want if want in headers else by_norm.get(norm(want))
            if chosen is None:
                raise ColumnError(f"configured column {want!r} for {kind}.{fld} not found; headers: {headers}")
        else:
            for syn in synonyms:
                cand = by_norm.get(syn)
                if cand and cand not in taken:
                    chosen = cand
                    break
        if chosen:
            taken.add(chosen)
        out[fld] = chosen
    missing = [f for f in required if not out.get(f)]
    if missing:
        raise ColumnError(
            f"could not find {kind} column(s) {missing}; headers were {headers}. "
            f"Name them under [columns.{kind}] in the config."
        )
    return out
