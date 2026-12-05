from decimal import Decimal as D
from pathlib import Path

import pytest

from budget_var import periods
from budget_var.config import Config, MappingRule, from_dict
from budget_var.ledger import IGNORE, Mapper, build_actuals, load_budget, load_coa, load_gl, load_tb
from budget_var.money import parse_money
from budget_var.pack import build
from budget_var.tables import ColumnError, resolve

from .conftest import write_csv


@pytest.mark.parametrize("raw, want", [
    ("$1,234.50", "1234.50"), ("(1,234.50)", "-1234.50"), ("1234.50-", "-1234.50"), ("", "0"),
    (" -12 ", "-12"), (12.5, "12.5"), (7, "7"),
])
def test_parse_money(raw, want):
    assert parse_money(raw) == D(want)


def test_parse_money_rejects_text():
    with pytest.raises(ValueError):
        parse_money("abc")


@pytest.mark.parametrize("raw, want", [
    ("2026-03-15", "2026-03"), ("2026/3", "2026-03"), ("03/15/2026", "2026-03"), ("3/2026", "2026-03"),
    ("Mar 2026", "2026-03"), ("Mar-26", "2026-03"), ("202603", "2026-03"), ("2026 March", "2026-03"),
])
def test_parse_month(raw, want):
    assert periods.parse_month(raw) == want


def test_parse_month_dayfirst_and_bare_names():
    assert periods.parse_month("15/03/2026", dayfirst=True) == "2026-03"
    assert periods.parse_month("Mar", default_year=2026) == "2026-03"
    with pytest.raises(ValueError):
        periods.parse_month("Mar")


def test_fiscal_periods_with_april_year():
    assert periods.ytd_months("2026-05", 4) == ["2026-04", "2026-05"]
    assert periods.qtd_months("2026-08", 4) == ["2026-07", "2026-08"]
    assert periods.fy_months("2026-02", 4)[0] == "2025-04"
    assert periods.fiscal_quarter("2026-02", 4) == 4


def test_column_autodetect_and_override():
    cols = resolve(["Posting Date", "GL Account", "Memo", "Payee", "Dr", "Cr"], "gl")
    assert cols["date"] == "Posting Date" and cols["account"] == "GL Account"
    assert cols["vendor"] == "Payee" and cols["debit"] == "Dr" and cols["credit"] == "Cr"
    cols = resolve(["When", "Acct#", "Amt"], "gl", {"date": "When", "account": "Acct#", "amount": "Amt"})
    assert cols["date"] == "When" and cols["amount"] == "Amt"
    with pytest.raises(ColumnError, match="date"):
        resolve(["Foo", "Account"], "gl", required=("date", "account"))
    with pytest.raises(ColumnError, match="not found"):
        resolve(["Date"], "gl", {"date": "Missing"})


def _coa(tmp_path: Path):
    path = write_csv(tmp_path / "coa.csv", ["Account", "Name", "Type", "Group"], [
        ["6100", "Marketing", "opex", "Marketing"], ["6300", "Software", "opex", "G&A"],
        ["6310", "Software, design", "opex", "G&A"], ["4000", "Sales", "Revenue", "Sales"]])
    return load_coa(path, Config())


def test_mapping_rule_order(tmp_path):
    coa = _coa(tmp_path)
    rules = [MappingRule("prefix", "63", "6300"), MappingRule("prefix", "631", "6310"),
             MappingRule("regex", r"^6100-\d+$", "6100"), MappingRule("exact", "SW-1", "6300"),
             MappingRule("prefix", "1", IGNORE)]
    m = Mapper(coa, rules)
    assert m.map("6100") == ("6100", "chart")
    assert m.map("SW-1") == ("6300", "exact")
    assert m.map("6315")[0] == "6310"  # longest prefix wins
    assert m.map("6399")[0] == "6300"
    assert m.map("6100-07")[0] == "6100"
    assert m.map("1000")[0] == IGNORE
    assert m.map("9999") == (None, "unmapped")
    with pytest.raises(ValueError, match="unknown account"):
        Mapper(coa, [MappingRule("exact", "x", "0000")])


def test_unmapped_report(tmp_path):
    coa = _coa(tmp_path)
    gl = write_csv(tmp_path / "gl.csv", ["Date", "Account", "Account Name", "Amount"], [
        ["2026-01-02", "6100", "Marketing", "100"], ["2026-01-03", "7450", "Mystery", "40"],
        ["2026-02-03", "7450", "Mystery", "60"], ["2026-02-04", "1000", "Cash", "999"],
        ["2026-02-05", "8000", "", "-5"]])
    cfg = Config(rules=[MappingRule("prefix", "1", IGNORE)])
    actuals = build_actuals(load_gl(gl, cfg), coa, cfg)
    report = {u.source_account: u for u in actuals.unmapped}
    assert set(report) == {"7450", "8000"}  # 1000 is ignored on purpose
    assert report["7450"].total == D("100") and report["7450"].lines == 2
    assert (report["7450"].first_month, report["7450"].last_month) == ("2026-01", "2026-02")
    assert report["7450"].source_name == "Mystery"
    assert actuals.by_account == {("6100", "2026-01"): D("100")}


def test_sign_convention_flips_income_only(tmp_path):
    coa = _coa(tmp_path)
    gl = write_csv(tmp_path / "gl.csv", ["Date", "Account", "Amount"], [
        ["2026-01-02", "4000", "-500"], ["2026-01-02", "6100", "200"]])
    debit_pos = build_actuals(load_gl(gl, Config()), coa, Config())
    assert debit_pos.by_account[("4000", "2026-01")] == D("500")
    assert debit_pos.by_account[("6100", "2026-01")] == D("200")
    natural = Config(sign_convention="natural")
    nat = build_actuals(load_gl(gl, natural), coa, natural)
    assert nat.by_account[("4000", "2026-01")] == D("-500")


def test_budget_long_and_wide_layouts(tmp_path):
    coa = _coa(tmp_path)
    long = write_csv(tmp_path / "b1.csv", ["Account", "Month", "Amount"], [["6100", "2026-01", "1,000"],
                                                                           ["9999", "2026-01", "5"]])
    budget, warnings = load_budget(long, Config(), coa)
    assert budget == {("6100", "2026-01"): D("1000")}
    assert warnings and "9999" in warnings[0]
    wide = write_csv(tmp_path / "b2.csv", ["Account", "Jan", "Feb"], [["6100", "10", "20"]])
    with pytest.raises(ColumnError, match="budget_year"):
        load_budget(wide, Config(), coa)
    budget, _ = load_budget(wide, Config(budget_year=2026), coa)
    assert budget == {("6100", "2026-01"): D("10"), ("6100", "2026-02"): D("20")}


def test_tb_ytd_balances_become_monthly_activity(tmp_path):
    coa = _coa(tmp_path)
    tb = write_csv(tmp_path / "tb.csv", ["Account", "Period", "Balance"], [
        ["6100", "2025-12", "900"], ["6100", "2026-01", "100"], ["6100", "2026-02", "250"],
        ["4000", "2026-01", "-1000"], ["4000", "2026-02", "-2500"]])
    cfg = Config(tb_mode="ytd_balance")
    actuals = build_actuals(load_tb(tb, cfg), coa, cfg, has_detail=False)
    assert actuals.by_account[("6100", "2026-01")] == D("100")  # new fiscal year restarts
    assert actuals.by_account[("6100", "2026-02")] == D("150")
    assert actuals.by_account[("4000", "2026-02")] == D("1500")


def test_tb_and_gl_give_the_same_pack(synthetic):
    p = synthetic["paths"]
    tb_pack = build(coa_path=p["coa"], budget_path=p["budget"], tb_path=p["tb"], drivers_path=p["drivers"],
                    cfg=synthetic["cfg"], as_of="2026-09")
    gl_pack = synthetic["pack"]
    for a, b in zip(tb_pack.lines, gl_pack.lines, strict=True):
        assert a.key == b.key
        for scope in ("month", "qtd", "ytd"):
            assert a.scopes[scope] == b.scopes[scope]
    assert [u.source_account for u in tb_pack.actuals.unmapped] == ["7450"]
    assert any("trial balance" in c.text for c in tb_pack.comments)


def test_xlsx_input(tmp_path, tiny):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Txn Date", "Acct", "Name", "Net Amount"])
    import datetime as dt

    ws.append([dt.datetime(2026, 1, 5), 4000, "Customer 1", -10000])
    ws.append([dt.datetime(2026, 1, 6), 6000, "Landlord", 2000.5])
    path = tmp_path / "gl.xlsx"
    wb.save(path)
    lines = load_gl(path, Config())
    assert [(ln.month, ln.source_account, ln.amount) for ln in lines] == [
        ("2026-01", "4000", D("-10000")), ("2026-01", "6000", D("2000.5"))]


def test_config_validation():
    with pytest.raises(ValueError):
        from_dict({"mapping": [{"match": "fuzzy", "pattern": "x", "account": "1"}]})
    with pytest.raises(ValueError):
        from_dict({"forecast": {"methods": ["prophet"]}})
    cfg = from_dict({"forecast": {"methods": ["ses"]}})
    assert cfg.methods[0] == "naive"  # the baseline is always scored
