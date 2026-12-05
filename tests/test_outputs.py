import csv
import json
import re
from decimal import Decimal as D

import pytest

from budget_var import export, synth
from budget_var.cli import main
from budget_var.evaluate import variance_eval
from budget_var.report_html import render

EM_DASH = chr(0x2014)


def test_csv_guard():
    assert export.guard("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert export.guard("+cmd") == "'+cmd"
    assert export.guard("@SUM(A1)") == "'@SUM(A1)"
    assert export.guard("-2+3") == "'-2+3"
    assert export.guard("-1234.50") == "-1234.50"  # plain negative number stays numeric
    assert export.guard("Rent") == "Rent"
    assert export.guard(D("-5")) == D("-5")


def test_csv_output_is_guarded(tmp_path):
    path = tmp_path / "x.csv"
    export.write_csv(path, [{"vendor": "=cmd|' /C calc'!A0", "amount": D("-12.50")}])
    rows = list(csv.reader(path.open(encoding="utf-8")))
    assert rows[1] == ["'=cmd|' /C calc'!A0", "-12.50"]


def test_json_pack(synthetic, tmp_path):
    path = export.write_json(synthetic["pack"], tmp_path / "pack.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["as_of"] == "2026-09"
    assert data["scope_months"]["qtd"] == ["2026-07", "2026-08", "2026-09"]
    assert data["unmapped"][0]["source_account"] == "7450"
    ni = next(r for r in data["pl"] if r["key"] == "net_income")
    assert D(ni["month_actual"]) - D(ni["month_budget"]) == D(ni["month_variance"])
    assert all(c["draft"].startswith("DRAFT") for c in data["commentary"])
    assert data["backtest"] and all("beats_naive" in r for r in data["backtest"])


def test_xlsx_pack_formatting(synthetic, tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from budget_var.xlsx import MAT_FAV, MAT_UNFAV, MONEY, write_xlsx

    path = write_xlsx(synthetic["pack"], tmp_path / "pack.xlsx")
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["Summary", "P&L vs Budget", "Commentary", "Flex and PVM", "Detail", "Forecast",
                             "Outlook", "Unmapped"]
    ws = wb["P&L vs Budget"]
    rules = [(str(rng.sqref), r.formula[0]) for rng in ws.conditional_formatting for r in rng.rules]
    assert len(rules) == 6  # fav and unfav for month, QTD, YTD
    assert any(MAT_UNFAV in f for _, f in rules) and any(MAT_FAV in f for _, f in rules)
    assert ws.freeze_panes == "B4"
    assert ws["B4"].number_format == MONEY
    flags = {ws.cell(row=r, column=6).value for r in range(4, ws.max_row + 1)}
    assert MAT_UNFAV in flags
    labels = [ws.cell(row=r, column=1).value for r in range(4, ws.max_row + 1)]
    assert "Net income" in labels and "Gross profit" in labels
    assert wb["Unmapped"]["A2"].value == "7450"
    assert wb["Commentary"]["F2"].value.startswith("DRAFT")


def test_xlsx_guards_formula_text(synthetic, tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from budget_var.xlsx import write_xlsx

    pack = synthetic["pack"]
    pack.actuals.unmapped[0].source_name = "=1+1"
    try:
        wb = openpyxl.load_workbook(write_xlsx(pack, tmp_path / "p.xlsx"))
        assert wb["Unmapped"]["B2"].value == "'=1+1"
    finally:
        pack.actuals.unmapped[0].source_name = synth.UNMAPPED_NAME


def test_html_report_is_self_contained(synthetic):
    page = render(synthetic["pack"])
    assert not re.search(r"https?://", page)  # no external requests
    assert "<link" not in page and "@import" not in page
    assert page.count("<svg") >= 3 * 2 + 1  # bars and bridge per scope, plus fans
    assert 'class="poster"' in page and "prefers-color-scheme:dark" in page and 'data-theme="dark"' in page
    for view in ("v-overview", "v-pl", "v-variances", "v-forecast", "v-unmapped"):
        assert f'id="{view}"' in page
    assert "drafts to edit" in page
    assert EM_DASH not in page


def test_cli_end_to_end(tmp_path, capsys):
    data = tmp_path / "data"
    assert main(["generate", "--out", str(data), "--seed", "3"]) == 0
    out = tmp_path / "out"
    rc = main(["run", "--gl", str(data / "gl.csv"), "--budget", str(data / "budget.csv"), "--coa",
               str(data / "coa.csv"), "--drivers", str(data / "drivers.csv"), "--config",
               str(data / "budget-var.toml"), "--out", str(out), "--format", "csv,json,html"])
    assert rc == 0
    text = capsys.readouterr().out
    assert "unmapped GL accounts: 1" in text
    produced = sorted(p.name for p in out.rglob("*") if p.is_file())
    assert "report.html" in produced and "pack.json" in produced and "pl.csv" in produced
    for p in out.rglob("*"):
        if p.is_file():
            body = p.read_text(encoding="utf-8")
            assert str(tmp_path) not in body and str(tmp_path.as_posix()) not in body  # no local paths
            assert EM_DASH not in body


def test_cli_reports_bad_input(tmp_path, capsys):
    bad = tmp_path / "coa.csv"
    bad.write_text("Account,Type\n4000,mystery\n", encoding="utf-8")
    rc = main(["run", "--gl", str(bad), "--budget", str(bad), "--coa", str(bad), "--out", str(tmp_path / "o")])
    assert rc == 2
    assert "unknown account type" in capsys.readouterr().err


def test_generator_is_deterministic_and_balanced():
    a, b = synth.generate(5), synth.generate(5)
    assert a.lines == b.lines and a.budget == b.budget
    assert synth.generate(6).lines != a.lines
    # GL lines for an account-month add up to the generated actual
    total = sum(D(r["Debit"] or "0") for r in a.lines if r["Account"] == "6300" and r["Posting Date"][:7] == "2026-02")
    assert total == a.actual[("6300", "2026-02")]


def test_variance_flags_against_ground_truth():
    rows = variance_eval((1,))
    r = rows[0]
    assert r["unmapped_found"]
    assert r["truth"] > 10
    assert r["precision"] >= 0.8 and r["recall"] >= 0.8
