from decimal import Decimal as D

import pytest

from budget_var.config import Config, Materiality, from_dict
from budget_var.ledger import AccountType, favorable_sign
from budget_var.pack import build
from budget_var.variance import compare, flex_split, is_material, pvm_split


def test_favorable_sign_by_account_type():
    assert favorable_sign(AccountType.REVENUE) == 1
    assert favorable_sign(AccountType.OTHER_INCOME) == 1
    assert favorable_sign(AccountType.COGS) == -1
    assert favorable_sign(AccountType.OPEX) == -1
    assert favorable_sign(AccountType.OTHER_EXPENSE) == -1


@pytest.mark.parametrize(
    "kind, actual, budget, status",
    [
        (AccountType.REVENUE, "120", "100", "favorable"),
        (AccountType.REVENUE, "80", "100", "unfavorable"),
        (AccountType.COGS, "120", "100", "unfavorable"),
        (AccountType.COGS, "80", "100", "favorable"),
        (AccountType.OPEX, "120", "100", "unfavorable"),
        (AccountType.OTHER_INCOME, "120", "100", "favorable"),
        (AccountType.OTHER_EXPENSE, "80", "100", "favorable"),
        (AccountType.OPEX, "100", "100", "flat"),
    ],
)
def test_status_follows_account_type(kind, actual, budget, status):
    c = compare(D(actual), D(budget), favorable_sign(kind), Materiality())
    assert c.status == status
    assert c.variance == D(actual) - D(budget)
    assert c.favorable_variance == c.variance * favorable_sign(kind)


def test_materiality_needs_both_thresholds():
    rule = Materiality(pct=D("10"), abs=D("1000"), mode="and")
    assert is_material(D("1500"), D("10000"), rule)  # 15% and $1,500
    assert not is_material(D("1500"), D("100000"), rule)  # $1,500 but 1.5%
    assert not is_material(D("500"), D("1000"), rule)  # 50% but $500
    assert is_material(D("-1000"), D("10000"), rule)  # exactly on both thresholds, negative
    assert not is_material(D("999.99"), D("5000"), rule)


def test_materiality_or_mode_and_zero_budget():
    rule_or = Materiality(pct=D("10"), abs=D("1000"), mode="or")
    assert is_material(D("500"), D("1000"), rule_or)
    assert is_material(D("1500"), D("100000"), rule_or)
    rule = Materiality(pct=D("10"), abs=D("1000"))
    assert is_material(D("1200"), D("0"), rule)  # no budget: dollar test decides
    assert not is_material(D("800"), D("0"), rule)
    assert not is_material(D("0"), D("0"), rule_or)


def test_group_materiality_from_config():
    cfg = from_dict({"materiality": {"pct": 10, "abs": 1000, "groups": {"Marketing": {"pct": 25}}}})
    assert cfg.rule_for("Marketing") == Materiality(D("25"), D("1000"), "and")  # abs inherited
    assert cfg.rule_for("Anything") == Materiality(D("10"), D("1000"), "and")
    with pytest.raises(ValueError):
        from_dict({"materiality": {"mode": "maybe"}})


def test_hand_computed_month_qtd_ytd(tiny):
    """February 2026, fiscal year from January. Checked by hand:

    Sales: Feb actual 12,000 vs 11,000 -> +1,000 (9.1%) favorable, not material (9.1% < 10%).
           YTD 22,000 vs 22,000 -> 0.
    Materials: Feb 5,000 vs 4,400 -> +600 (13.6%) unfavorable, not material ($600 < $1,000).
    Ads: Feb 3,000 vs 1,000 -> +2,000 (200%) unfavorable and material. YTD 4,000 vs 2,000.
    Net income Feb: 12,000 - 5,000 - 2,000 - 3,000 + 50 - 30 = 2,020
          budget: 11,000 - 4,400 - 2,000 - 1,000 + 40 - 25 = 3,615 -> -1,595 unfavorable.
    Gross profit YTD: (10,000 + 12,000) - (4,000 + 5,000) = 13,000 vs 22,000 - 8,800 = 13,200.
    """
    pack = build(coa_path=tiny["coa"], budget_path=tiny["budget"], gl_path=tiny["gl"], cfg=Config())
    assert pack.as_of == "2026-02"
    r = pack.result
    sales = r.line("4000").scopes
    month = sales["month"]
    assert (month.actual, month.budget, month.variance) == (D("12000"), D("11000"), D("1000"))
    assert sales["month"].pct == D("9.1") and sales["month"].status == "favorable" and not sales["month"].material
    assert sales["ytd"].variance == 0 and sales["qtd"].variance == 0

    mats = r.line("5000").scopes["month"]
    assert mats.variance == D("600") and mats.pct == D("13.6") and mats.status == "unfavorable"
    assert not mats.material

    ads = r.line("6100").scopes
    assert ads["month"].variance == D("2000") and ads["month"].pct == D("200.0")
    assert ads["month"].material and ads["month"].status == "unfavorable"
    assert (ads["ytd"].actual, ads["ytd"].budget) == (D("4000"), D("2000"))

    ni = r.line("net_income").scopes["month"]
    assert (ni.actual, ni.budget, ni.variance, ni.status) == (D("2020"), D("3615"), D("-1595"), "unfavorable")
    gp = r.line("gross_profit").scopes["ytd"]
    assert (gp.actual, gp.budget) == (D("13000"), D("13200"))
    assert r.line("7000").scopes["month"].status == "favorable"  # other income above budget
    assert r.line("7100").scopes["month"].status == "unfavorable"  # other expense above budget


def test_flex_split_hand_example():
    # budget 1,000 units at 3.10 = 3,100; actual 1,200 units at 3.40 = 4,080
    flexed, volume, rate = flex_split(D("3100"), D("4080"), D("1000"), D("1200"))
    assert flexed == D("3720")
    assert volume == D("620.00")
    assert rate == D("360.00")
    assert volume + rate == D("980")


def test_flex_split_rounding_residual_goes_to_rate():
    flexed, volume, rate = flex_split(D("100.00"), D("105.00"), D("3"), D("4"))
    assert volume == D("33.33")
    assert rate == D("-28.33")
    assert volume + rate == D("5.00")


def test_flex_split_zero_budget_units():
    flexed, volume, rate = flex_split(D("500"), D("650"), D("0"), D("10"))
    assert flexed == D("500") and volume == 0 and rate == D("150")


def test_pvm_hand_example():
    # X: budget 100 u @ 10, actual 120 u @ 11.  Y: budget 100 u @ 20, actual 60 u @ 21.
    # variance = (1,320 + 1,260) - (1,000 + 2,000) = -420
    # volume = (180 - 200) * 15 = -300; mix = 30*10 + (-30)*20 = -300; price = 120*1 + 60*1 = 180
    volume, mix, price = pvm_split([(D("1000"), D("1320"), D("100"), D("120")),
                                    (D("2000"), D("1260"), D("100"), D("60"))])
    assert (volume, mix, price) == (D("-300.00"), D("-300.00"), D("180.00"))
    assert volume + mix + price == D("-420")


def test_pvm_rejects_zero_budget_units():
    with pytest.raises(ValueError):
        pvm_split([(D("0"), D("10"), D("0"), D("1")), (D("10"), D("10"), D("1"), D("1"))])


def test_engine_flex_and_pvm_parts_add_up(synthetic):
    pack = synthetic["pack"]
    assert pack.result.flex and pack.result.pvm
    for row in pack.result.flex:
        assert row.volume_effect + row.rate_effect == row.actual - row.budget
    for row in pack.result.pvm:
        assert row.volume_effect + row.mix_effect + row.price_effect == row.actual - row.budget
    salaries = next(r for r in pack.result.flex if r.account == "6000" and r.scope == "month")
    assert salaries.driver == "headcount" and salaries.effect_name == "rate"
    kettles = next(r for r in pack.result.flex if r.account == "4000" and r.scope == "month")
    assert kettles.effect_name == "price"


def test_bridge_adds_up(synthetic):
    """Favorable variances of every account sum to the net income variance."""
    pack = synthetic["pack"]
    for scope in ("month", "qtd", "ytd"):
        total = sum((ln.scopes[scope].favorable_variance for ln in pack.lines if ln.level == "account"), D(0))
        assert total == pack.result.line("net_income").scopes[scope].variance
