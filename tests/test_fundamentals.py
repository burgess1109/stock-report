from datetime import date, timedelta

import pandas as pd
import pytest

from finmind_helpers import load
from stock_report.dates import years_before
from stock_report.metrics import fundamentals as f


def rev_frame(items: dict[tuple[int, int], float]) -> pd.DataFrame:
    rows = []
    for (y, m), r in items.items():
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        rows.append({"date": date(ny, nm, 1), "revenue_year": y, "revenue_month": m, "revenue": r})
    return pd.DataFrame(rows)


def months(start: tuple[int, int], n: int):
    y, m = start
    for _ in range(n):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


# ---- 7.1 月營收 ----


def test_month_from_revenue_fields_not_date():
    t = f.revenue_table(pd.DataFrame([{"date": date(2026, 11, 1), "revenue_year": 2026, "revenue_month": 10, "revenue": 1}]))
    assert (t.iloc[0]["year"], t.iloc[0]["month"]) == (2026, 10)


def test_yoy():
    t = f.revenue_table(rev_frame({(2025, 10): 100e8, (2026, 10): 120e8}))
    assert t.iloc[0]["yoy"] == 20.00


def test_mom():
    t = f.revenue_table(rev_frame({(2026, 9): 100.0, (2026, 10): 90.0}))
    assert t.iloc[0]["mom"] == -10.00


def test_missing_last_year():
    t = f.revenue_table(rev_frame({(2026, 10): 120.0}))
    assert t.iloc[0]["yoy"] is None and not t.iloc[0]["has_last_year"]


def test_nonpositive_base_missing():
    t = f.revenue_table(rev_frame({(2026, 9): 0.0, (2026, 10): 5.0}))
    assert t.iloc[0]["mom"] is None


def test_ttm_yoy():
    items = {k: 100.0 for k in months((2024, 11), 12)}  # 2024-11 ~ 2025-10 合計 1,200
    items.update({k: 110.0 for k in months((2025, 11), 12)})  # 2025-11 ~ 2026-10 合計 1,320
    cum = f.cumulative_revenue(f.revenue_table(rev_frame(items)))
    assert cum.ttm_yoy == 10.00
    assert cum.ytd_yoy == 10.00


def test_ytd_missing_month():
    items = {k: 100.0 for k in months((2025, 1), 22)}  # 2025-01 ~ 2026-10
    del items[(2025, 3)]
    cum = f.cumulative_revenue(f.revenue_table(rev_frame(items)))
    assert cum.ytd_yoy is None


def test_real_fixture_24_months():
    frame = pd.DataFrame(load("TaiwanStockMonthRevenue_2330.json")["data"])
    t = f.revenue_table(frame)
    recent = t.head(24)
    assert len(recent) == 24
    assert recent["yoy"].notna().all()
    assert list(zip(recent["year"], recent["month"])) == sorted(zip(recent["year"], recent["month"]), reverse=True)


# ---- 7.2 估值 ----


def per_frame(values) -> pd.DataFrame:
    start = date(2024, 1, 1)
    return pd.DataFrame(
        {"date": [start + timedelta(days=i) for i in range(len(values))], "PER": values, "PBR": values, "dividend_yield": values}
    )


def test_percentile():
    values = [float(i) for i in range(1, 721)]  # 720 個有效交易日
    values[-1] = 539.0  # 最新值；小於或等於它的有 1～539 與最新值本身，共 540 日
    s = f.valuation_stat(per_frame(values), "PER", exclude_zero=True)
    assert s.percentile == 75.00
    assert s.days == 720


def test_loss_days_excluded():
    values = [0.0] * 100 + [10.0, 20.0, 30.0]
    s = f.valuation_stat(per_frame(values), "PER", exclude_zero=True)
    assert s.excluded_days == 100
    assert (s.minimum, s.maximum, s.median) == (10.0, 30.0, 20.0)
    assert s.latest == 30.0


def test_latest_zero_per_has_no_latest():
    s = f.valuation_stat(per_frame([10.0, 0.0]), "PER", exclude_zero=True)
    assert s.latest is None and s.percentile is None


def test_valuation_uses_source_values():
    frame = pd.DataFrame(load("TaiwanStockPER_2330.json")["data"])
    frame["date"] = frame["date"].map(date.fromisoformat)
    v = f.valuation(frame, frame.iloc[-1]["date"])
    assert v["PER"]["3y"].latest == frame.iloc[-1]["PER"]
    assert v["PER"]["10y"].latest == frame.iloc[-1]["PER"]


# ---- 7.3 股利 ----


def div_rows(rows):
    cols = [
        "date", "year", "CashEarningsDistribution", "CashStatutorySurplus", "StockEarningsDistribution",
        "StockStatutorySurplus", "CashExDividendTradingDate", "StockExDividendTradingDate",
    ]
    return pd.DataFrame(rows, columns=cols)


@pytest.mark.parametrize("text,year", [("113年第2季", 2024), ("104年", 2015), ("2025", 2025), ("", None)])
def test_dividend_year(text, year):
    assert f.dividend_year(text) == year


def test_quarterly_merged():
    rows = [
        (None, f"114年第{q}季", amt, 0.0, 0.0, 0.0, date(2025, 3 * q, 10), None)
        for q, amt in zip(range(1, 5), [4.5, 4.5, 5.0, 5.0])
    ]
    t = f.dividend_table(div_rows(rows))
    assert t[0].year == 2025
    assert round(t[0].cash, 2) == 19.00
    assert len(t[0].cash_ex_dates) == 4


def test_zero_year_kept():
    t = f.dividend_table(div_rows([(None, "110年", 0.0, 0.0, 0.0, 0.0, None, None)]))
    assert len(t) == 1 and t[0].cash == 0.0 and t[0].stock == 0.0


def test_only_10_years():
    rows = [(None, f"{100 + i}年", 1.0, 0.0, 0.0, 0.0, None, None) for i in range(13)]
    t = f.dividend_table(div_rows(rows))
    assert [g.year for g in t] == list(range(2023, 2013, -1))


def test_real_fixture_dividends():
    frame = pd.DataFrame(load("TaiwanStockDividend_2330.json")["data"])
    for col in ("CashExDividendTradingDate", "StockExDividendTradingDate"):
        frame[col] = frame[col].map(lambda s: date.fromisoformat(s) if s else None)
    t = f.dividend_table(frame)
    y2024 = next(g for g in t if g.year == 2024)
    assert len(y2024.cash_ex_dates) == 4


def test_dividend_nan_fields_treated_as_zero():
    rows = [(None, "114年第1季", float("nan"), 0.5, None, float("nan"), date(2025, 3, 10), float("nan"))]
    t = f.dividend_table(div_rows(rows))
    assert t[0].cash == 0.5 and t[0].stock == 0.0
    assert t[0].stock_ex_dates == []


def test_dividend_missing_ex_date_column_does_not_crash(tmp_path):
    from finmind_helpers import FakeFinMind, make_client
    from stock_report.data.finmind import DIVIDEND

    fake = FakeFinMind()
    data = load("TaiwanStockDividend_2330.json")
    for row in data["data"]:
        row.pop("StockExDividendTradingDate")
    fake.override[DIVIDEND] = (200, data)
    result = make_client(tmp_path, fake).fetch(DIVIDEND, "2330", date(2015, 1, 1), date(2026, 12, 4))
    assert result.ok
    assert f.dividend_table(result.frame)[0].stock_ex_dates == []



def _daily(start: date, values: list[float]) -> pd.DataFrame:
    days = pd.bdate_range(start, periods=len(values)).date
    return pd.DataFrame({"date": days, "PER": values, "PBR": values, "dividend_yield": values})


def test_valuation_two_windows():
    # 2016-12-05 起的 10 年資料：近 3 年的最小值較高，近 10 年包含較早的低點
    n = 2600
    values = [5.0 if i < 1000 else 20.0 + (i % 7) for i in range(n)]
    frame = _daily(date(2016, 12, 5), values)
    base = frame.iloc[-1]["date"]
    v = f.valuation(frame, base)
    three, ten = v["PER"]["3y"], v["PER"]["10y"]
    assert three.start_date >= years_before(base, 3)
    assert ten.start_date == date(2016, 12, 5)
    assert ten.minimum == 5.0 and three.minimum == 20.0
    assert ten.days > three.days


def test_valuation_insufficient_10_years():
    frame = _daily(date(2020, 3, 2), [10.0] * 300)
    v = f.valuation(frame, frame.iloc[-1]["date"])
    assert v["PER"]["10y"].start_date == date(2020, 3, 2)


def test_valuation_excluded_days_per_window():
    frame = _daily(date(2016, 12, 5), [0.0] * 100 + [10.0] * 2500)
    v = f.valuation(frame, frame.iloc[-1]["date"])
    assert v["PER"]["10y"].excluded_days == 100
    assert v["PER"]["3y"].excluded_days == 0


def test_start_is_late_tolerance():
    window = date(2016, 12, 4)  # 星期日
    assert not f.start_is_late(date(2016, 12, 5), window)
    assert not f.start_is_late(date(2016, 12, 18), window)  # 14 日以內
    assert f.start_is_late(date(2016, 12, 19), window)
    assert f.start_is_late(date(2020, 3, 2), window)
    assert not f.start_is_late(None, window)
