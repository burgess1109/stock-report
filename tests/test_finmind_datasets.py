from datetime import date, datetime

from finmind_helpers import FakeFinMind, make_client
from stock_report.config import TAIPEI
from stock_report.data.finmind import (
    BALANCE,
    CASH_FLOW,
    DIVIDEND,
    INCOME,
    INSTITUTIONAL,
    MARGIN,
    PER,
    REVENUE,
    SHAREHOLDING,
    SHORT_SALE,
    periods,
)

TODAY = date(2026, 12, 4)


def test_periods():
    p = periods(TODAY)
    assert p[INSTITUTIONAL] == date(2026, 8, 6)  # 120 日
    assert p[MARGIN] == date(2026, 8, 6)
    assert p[PER] == date(2016, 12, 4)  # 10 年
    assert p[REVENUE] == date(2023, 11, 1)  # 36 個營收月份 + date 欄位位移
    assert p[DIVIDEND] == date(2015, 1, 1)


def test_periods_leap_day():
    assert periods(date(2028, 2, 29))[PER] == date(2018, 2, 28)


def fetch_all(tmp_path):
    fake = FakeFinMind()
    return make_client(tmp_path, fake).fetch_all("2330", TODAY), fake


def test_requests_use_periods(tmp_path):
    _, fake = fetch_all(tmp_path)
    starts = {r.url.params["dataset"]: r.url.params["start_date"] for r in fake.requests}
    assert starts[INSTITUTIONAL] == "2026-08-06"
    assert starts[REVENUE] == "2023-11-01"


def test_institutional_frame(tmp_path):
    results, _ = fetch_all(tmp_path)
    r = results[INSTITUTIONAL]
    assert r.ok and r.meta.source == "FinMind TaiwanStockInstitutionalInvestorsBuySell"
    assert list(r.frame.columns) == ["date", "name", "buy", "sell"]
    assert isinstance(r.frame["date"].iloc[0], date)
    assert str(r.frame["buy"].dtype) == "Int64"
    assert r.meta.latest_date == max(r.frame["date"])
    assert r.meta.fetched_at == datetime(2026, 12, 4, 22, tzinfo=TAIPEI)
    assert not r.meta.from_cache


def test_margin_frame(tmp_path):
    results, _ = fetch_all(tmp_path)
    f = results[MARGIN].frame
    assert list(f.columns) == ["date", "margin_balance", "margin_limit", "short_balance"]
    assert f.iloc[0]["margin_balance"] == 35219


def test_revenue_frame(tmp_path):
    results, _ = fetch_all(tmp_path)
    f = results[REVENUE].frame
    assert f.iloc[0]["revenue_year"] == 2023 and f.iloc[0]["revenue_month"] == 10


def test_per_frame(tmp_path):
    results, _ = fetch_all(tmp_path)
    f = results[PER].frame
    assert str(f["PER"].dtype) == "Float64"
    assert f["date"].is_monotonic_increasing


def test_dividend_frame(tmp_path):
    results, _ = fetch_all(tmp_path)
    f = results[DIVIDEND].frame
    assert "year" in f.columns
    assert isinstance(f["CashExDividendTradingDate"].dropna().iloc[0], date)


def test_periods_extended():
    p = periods(TODAY)
    assert p[INCOME] == p[BALANCE] == p[CASH_FLOW] == date(2015, 1, 1)
    assert p[SHAREHOLDING] == p[SHORT_SALE] == date(2026, 8, 6)


def test_extended_datasets_requested_after_existing(tmp_path):
    _, fake = fetch_all(tmp_path)
    order = fake.datasets()
    assert order[:5] == [INSTITUTIONAL, MARGIN, PER, REVENUE, DIVIDEND]
    assert order[5:] == [INCOME, BALANCE, CASH_FLOW, SHAREHOLDING, SHORT_SALE]
    assert all(r.url.params["data_id"] == "2330" for r in fake.requests)


def fetch_code(tmp_path, dataset, code, start=date(2015, 1, 1)):
    return make_client(tmp_path, FakeFinMind()).fetch(dataset, code, start, TODAY)


def test_statements_wide_2408(tmp_path):
    inc = fetch_code(tmp_path, INCOME, "2408").frame
    assert list(inc.columns) == ["date", "Revenue", "GrossProfit", "OperatingIncome", "EquityAttributableToOwnersOfParent", "EPS", "NetIncome"]
    assert len(inc) == 47 and inc["date"].is_monotonic_increasing
    q3 = inc[inc["date"] == date(2026, 9, 30)].iloc[0]
    assert q3["Revenue"] == 133_648_966_000 and q3["NetIncome"] == 87_626_910_000
    bal = fetch_code(tmp_path, BALANCE, "2408").frame
    assert not any(c.endswith("_per") for c in bal.columns)
    assert bal.iloc[-1]["CashAndCashEquivalents"] == 289_927_660_000
    cf = fetch_code(tmp_path, CASH_FLOW, "2408").frame
    assert cf.iloc[-1]["CashFlowsFromOperatingActivities"] == 184_832_960_000


def test_statements_2881_net_income_fallback(tmp_path):
    inc = fetch_code(tmp_path, INCOME, "2881").frame
    assert inc["NetIncome"].notna().all()
    assert inc["GrossProfit"].isna().all()  # 金融業沒有這個科目
    bal = fetch_code(tmp_path, BALANCE, "2881").frame
    assert bal["CurrentAssets"].isna().all()


def test_statement_duplicates_keep_last():
    from stock_report.data.finmind import NORMALIZERS

    rows = [
        {"date": "2026-09-30", "type": "Revenue", "value": 1.0},
        {"date": "2026-09-30", "type": "Revenue", "value": 2.0},
        {"date": "2026-09-30", "type": "Revenue_per", "value": 99.0},
        {"date": "2026-09-30", "type": "SomethingElse", "value": 5.0},
    ]
    wide = NORMALIZERS[INCOME](rows)
    assert wide.iloc[0]["Revenue"] == 2.0
    assert "SomethingElse" not in wide.columns and "Revenue_per" not in wide.columns


def test_shareholding_frame(tmp_path):
    f = fetch_code(tmp_path, SHAREHOLDING, "2408", date(2026, 8, 6)).frame
    last = f.iloc[-1]
    assert last["date"] == date(2026, 12, 4)
    assert last["ForeignInvestmentShares"] == 495_006_716
    assert last["ForeignInvestmentSharesRatio"] == 15.97
    assert last["RecentlyDeclareDate"] == date(2026, 5, 12)


def test_short_sale_frame(tmp_path):
    f = fetch_code(tmp_path, SHORT_SALE, "2408", date(2026, 8, 6)).frame
    assert list(f.columns) == ["date", "sbl_balance", "short_balance"]
    last = f.iloc[-1]
    assert last["sbl_balance"] == 92_888_749 and last["short_balance"] == 1_905_000
    assert str(f["sbl_balance"].dtype) == "Int64"


def test_peer_periods():
    from stock_report.data.finmind import PEER_DATASETS, peer_periods

    p = peer_periods(TODAY)
    assert p[INCOME] == p[BALANCE] == date(2024, 1, 1)
    assert p[PER] == date(2026, 11, 4)
    assert p[REVENUE] == date(2025, 9, 1)
    assert PEER_DATASETS == (INCOME, BALANCE, PER, REVENUE)  # 不含現金流量表


def test_fetch_peer_four_requests(tmp_path):
    fake = FakeFinMind()
    make_client(tmp_path, fake).fetch_peer("2303", TODAY)
    assert fake.datasets() == [INCOME, BALANCE, PER, REVENUE]
    assert all(r.url.params["data_id"] == "2303" for r in fake.requests)


def test_peer_cache_hit_after_main_stock(tmp_path):
    # 先當本股抓過（起始日較早），之後當同業時命中快取
    fake = FakeFinMind()
    client = make_client(tmp_path, fake)
    client.fetch_all("2330", TODAY)
    n = len(fake.requests)
    client.fetch_peer("2330", TODAY)
    assert len(fake.requests) == n
