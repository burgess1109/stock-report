import tempfile
from datetime import date

import pandas as pd
import pytest

from finmind_helpers import FakeFinMind, error, make_client
from stock_report.data import finmind as fm
from stock_report.data.twse import ListedCompany, _parse_listing, _parse_stock_day_all
from stock_report.metrics import financial_statements
from stock_report.metrics import peers as p
from stock_report.metrics.financial_statements import NOT_APPLICABLE
from twse_helpers import load_fixture

TODAY = date(2026, 12, 4)


@pytest.fixture(scope="module")
def listing() -> dict[str, ListedCompany]:
    return _parse_listing(load_fixture("listing_24_17.json"))


@pytest.fixture(scope="module")
def closes() -> pd.DataFrame:
    return _parse_stock_day_all(load_fixture("stock_day_all_24_17.json"))


def comp(code, industry="24", shares=1000):
    return ListedCompany(code, f"公司{code}", "半導體業", None, None, industry, shares)


# ---- 4.1 候選與挑選 ----


def test_same_industry_excludes_self(listing, closes):
    c = p.candidates(listing, closes, "2408", "24")
    codes = {x.code for x in c.ranked}
    assert "2408" not in codes
    assert all(listing[x].industry_code == "24" for x in codes)
    assert len(c.ranked) + c.no_close + c.no_shares == sum(1 for v in listing.values() if v.industry_code == "24") - 1


def test_market_cap_2408(listing, closes):
    me = p.self_candidate(listing["2408"], closes)
    assert round(me.market_cap / 1e8, 2) == 12368.99


def test_no_close_excluded():
    listing = {"1": comp("1"), "2": comp("2"), "3": comp("3")}
    closes = pd.DataFrame({"code": ["1", "2", "3"], "close": [10.0, None, 20.0]})
    c = p.candidates(listing, closes, "1", "24")
    assert [x.code for x in c.ranked] == ["3"] and c.no_close == 1


def test_no_shares_excluded():
    listing = {"1": comp("1"), "2": comp("2", shares=None)}
    closes = pd.DataFrame({"code": ["1", "2"], "close": [10.0, 20.0]})
    c = p.candidates(listing, closes, "1", "24")
    assert c.ranked == [] and c.no_shares == 1


def test_top5_sorted(listing, closes):
    top = p.select(p.candidates(listing, closes, "2408", "24"))
    assert len(top) == 5
    caps = [x.market_cap for x in top]
    assert caps == sorted(caps, reverse=True)
    assert top[0].code == "2330"


def test_tie_broken_by_code():
    listing = {c: comp(c) for c in ("9", "5", "7")}
    closes = pd.DataFrame({"code": ["9", "5", "7"], "close": [10.0, 10.0, 10.0]})
    c = p.candidates(listing, closes, "0000", "24")
    assert [x.code for x in c.ranked] == ["5", "7", "9"]


def test_no_other_peers():
    listing = {"1": comp("1")}
    c = p.candidates(listing, pd.DataFrame({"code": ["1"], "close": [10.0]}), "1", "24")
    assert p.select(c) == []


# ---- 4.2 比較項目 ----


def fetch_peer(code, fake=None):
    with tempfile.TemporaryDirectory() as tmp:
        return make_client(tmp, fake or FakeFinMind()).fetch_peer(code, TODAY)


def test_row_matches_financial_section():
    results = fetch_peer("2408")
    row = p.peer_row(p.Candidate("2408", "南亞科", 358.5, 3_450_205_894), results, False, is_self=True)
    # 同業期間較短，但近 4 季數值須與本股財報區塊（2015 年起的資料）一致
    full = make_full_ttm("2408")
    assert row.gross_margin == full.profitability.gross_margin
    assert row.operating_margin == full.profitability.operating_margin
    assert row.roe == full.profitability.roe
    assert row.ttm_end == date(2026, 9, 30)


def make_full_ttm(code):
    from finmind_helpers import fixture_for

    inc = fm.NORMALIZERS[fm.INCOME](fixture_for(fm.INCOME, code)["data"])
    bal = fm.NORMALIZERS[fm.BALANCE](fixture_for(fm.BALANCE, code)["data"])
    return financial_statements.ttm(financial_statements.quarterly(inc, bal, None))


def test_row_dates_attached():
    row = p.peer_row(p.Candidate("2408", "南亞科", 1.0, 1), fetch_peer("2408"), False)
    assert row.ttm_end == date(2026, 9, 30)
    assert row.per_date is not None and row.per is not None
    assert row.revenue_month is not None and row.revenue_yoy is not None


def test_row_financial_not_applicable():
    row = p.peer_row(p.Candidate("2881", "富邦金", 1.0, 1), fetch_peer("2881"), True)
    assert row.gross_margin is NOT_APPLICABLE and row.operating_margin is NOT_APPLICABLE
    assert isinstance(row.roe, float)


def test_row_dataset_unavailable():
    fake = FakeFinMind()
    fake.override[fm.PER] = error("error_quota_synthetic.json")
    row = p.peer_row(p.Candidate("2408", "南亞科", 1.0, 1), fetch_peer("2408", fake), False)
    assert row.unavailable["per"] == "FinMind 請求額度已用完"
    assert row.gross_margin is not None  # 其他項目不受影響


def test_row_ttm_unavailable_has_reason():
    from stock_report.data.models import DatasetResult, DatasetStatus, SourceMeta

    results = fetch_peer("2408")
    inc = results[fm.INCOME]
    results[fm.INCOME] = DatasetResult(inc.name, DatasetStatus.OK, inc.meta, inc.frame.tail(2))  # 只有 2 季
    row = p.peer_row(p.Candidate("9999", "新上市", 1.0, 1), results, False)
    assert row.missing["gross_margin"] == "財報資料不足"
    assert "gross_margin" not in row.unavailable


def test_row_empty_revenue_has_reason():
    from stock_report.data.models import DatasetResult, DatasetStatus

    results = fetch_peer("2408")
    rev = results[fm.REVENUE]
    results[fm.REVENUE] = DatasetResult(rev.name, DatasetStatus.OK, rev.meta, rev.frame.iloc[0:0])
    row = p.peer_row(p.Candidate("2408", "南亞科", 1.0, 1), results, False)
    assert row.unavailable.get("revenue_yoy") == "查無資料" or row.missing.get("revenue_yoy") == "查無營收資料"
