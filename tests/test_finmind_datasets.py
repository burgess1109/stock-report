from datetime import date, datetime

from finmind_helpers import FakeFinMind, make_client
from stock_report.config import TAIPEI
from stock_report.data.finmind import DIVIDEND, INSTITUTIONAL, MARGIN, PER, REVENUE, periods

TODAY = date(2026, 12, 4)


def test_periods():
    p = periods(TODAY)
    assert p[INSTITUTIONAL] == date(2026, 8, 6)  # 120 日
    assert p[MARGIN] == date(2026, 8, 6)
    assert p[PER] == date(2023, 12, 4)  # 3 年
    assert p[REVENUE] == date(2023, 11, 1)  # 36 個營收月份 + date 欄位位移
    assert p[DIVIDEND] == date(2015, 1, 1)


def test_periods_leap_day():
    assert periods(date(2028, 2, 29))[PER] == date(2025, 2, 28)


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
