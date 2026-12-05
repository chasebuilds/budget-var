from __future__ import annotations

import csv
from pathlib import Path

import pytest

from budget_var import config as config_mod
from budget_var import synth
from budget_var.pack import build


def write_csv(path: Path, headers: list[str], rows: list[list[object]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        w.writerows(rows)
    return path


@pytest.fixture
def tiny(tmp_path: Path) -> dict[str, Path]:
    """A four-account company with numbers small enough to check by hand."""
    coa = write_csv(tmp_path / "coa.csv", ["Account", "Name", "Type", "Group"], [
        ["4000", "Sales", "revenue", "Sales"],
        ["5000", "Materials", "cogs", "Materials"],
        ["6000", "Rent", "opex", "Occupancy"],
        ["6100", "Ads", "opex", "Marketing"],
        ["7000", "Interest income", "other income", "Other"],
        ["7100", "Bank fees", "other", "Other"],
    ])
    # debit-positive GL: revenue and interest income are credits
    gl = write_csv(tmp_path / "gl.csv", ["Date", "Account", "Vendor", "Memo", "Debit", "Credit"], [
        ["2026-01-05", "4000", "Customer 1", "Jan sales", "", "10000"],
        ["2026-01-06", "5000", "Supplier 1", "Jan materials", "4000", ""],
        ["2026-01-07", "6000", "Landlord", "Jan rent", "2000", ""],
        ["2026-01-08", "6100", "Ad network", "Jan ads", "1000", ""],
        ["2026-02-05", "4000", "Customer 1", "Feb sales", "", "12000"],
        ["2026-02-06", "5000", "Supplier 1", "Feb materials", "5000", ""],
        ["2026-02-07", "6000", "Landlord", "Feb rent", "2000", ""],
        ["2026-02-08", "6100", "Ad network", "Feb ads", "1500", ""],
        ["2026-02-09", "6100", "Print shop", "Feb flyers", "1500", ""],
        ["2026-02-10", "7000", "Bank", "Interest", "", "50"],
        ["2026-02-11", "7100", "Bank", "Fees", "30", ""],
    ])
    budget = write_csv(tmp_path / "budget.csv", ["Account", "2026-01", "2026-02", "2026-03"], [
        ["4000", "11000", "11000", "11000"],
        ["5000", "4400", "4400", "4400"],
        ["6000", "2000", "2000", "2000"],
        ["6100", "1000", "1000", "1000"],
        ["7000", "40", "40", "40"],
        ["7100", "25", "25", "25"],
    ])
    return {"coa": coa, "gl": gl, "budget": budget, "dir": tmp_path}


@pytest.fixture(scope="session")
def synthetic(tmp_path_factory):
    out = tmp_path_factory.mktemp("synthetic")
    company = synth.generate(7, "2026-09")
    paths = synth.write(company, out)
    cfg = config_mod.load(paths["config"])
    pack = build(coa_path=paths["coa"], budget_path=paths["budget"], gl_path=paths["gl"],
                 drivers_path=paths["drivers"], cfg=cfg, as_of="2026-09")
    return {"company": company, "paths": paths, "cfg": cfg, "pack": pack, "dir": out}
