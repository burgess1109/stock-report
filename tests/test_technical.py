from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from conftest import FIXTURES
from stock_report.config import TAIPEI
from stock_report.metrics import technical as t


def load_prices() -> pd.DataFrame:
    df = pd.read_csv(FIXTURES / "prices_sample.csv", keep_default_na=True)
    df["date"] = df["date"].map(date.fromisoformat)
    df["note"] = df["note"].fillna("")
    df["not_comparable"] = df["not_comparable"].astype(bool)
    return df


@pytest.fixture(scope="module")
def prices() -> pd.DataFrame:
    return t.prepare(load_prices())


@pytest.fixture(scope="module")
def expected() -> pd.DataFrame:
    df = pd.read_csv(FIXTURES / "expected_indicators.csv")
    df["date"] = df["date"].map(date.fromisoformat)
    return df


@pytest.fixture(scope="module")
def daily(prices) -> pd.DataFrame:
    return t.daily_indicators(prices)


def assert_matches(actual: pd.Series, expected: pd.Series, tol: float = 1e-6) -> None:
    a, e = actual.to_numpy(dtype=float), expected.to_numpy(dtype=float)
    assert np.array_equal(np.isnan(a), np.isnan(e)), "缺值位置不同"
    mask = ~np.isnan(e)
    assert np.allclose(a[mask], e[mask], atol=tol, rtol=0)


def frame_of(closes, highs=None, lows=None) -> pd.DataFrame:
    n = len(closes)
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-05", periods=n, freq="B").date,
            "open": closes,
            "high": highs or closes,
            "low": lows or closes,
            "close": closes,
            "volume": [1000.0] * n,
        }
    )


# ---- 5.2 漲跌幅與均線 ----


def test_no_trade_day_excluded(prices):
    assert date(2025, 11, 12) not in set(prices["date"])
    assert len(prices) == 261


def test_change_pct_matches_expected(daily, expected):
    assert list(daily["date"]) == list(expected["date"])
    assert_matches(daily["change_pct"], expected["change_pct"])


def test_change_pct_basic():
    df = pd.DataFrame({"close": [105.0], "change": [5.0], "not_comparable": [False]})
    assert t.change_pct(df).iloc[0] == 5.00


def test_change_pct_not_comparable_is_missing():
    # 2408 在 2026-07-07：X0.00，前一日收 420.5，當日收 403
    df = pd.DataFrame({"close": [420.5, 403.0], "change": [11.0, np.nan], "not_comparable": [False, True]})
    pct = t.change_pct(df)
    assert pd.isna(pct.iloc[1])


@pytest.mark.parametrize("n", t.MA_PERIODS)
def test_ma_matches_expected(daily, expected, n):
    assert_matches(daily[f"MA{n}"], expected[f"MA{n}"])


def test_ma5_simple():
    assert t.sma(pd.Series([10.0, 11, 12, 13, 14]), 5).iloc[-1] == 12.0


def test_ma60_insufficient_data():
    assert t.sma(pd.Series(np.arange(59, dtype=float)), 60).isna().all()


def test_ma240_has_latest_value(daily):
    assert not pd.isna(daily["MA240"].iloc[-1])


# ---- 5.3 日 KD ----


def test_daily_kd_matches_expected(daily, expected):
    assert_matches(daily["K"], expected["K"])
    assert_matches(daily["D"], expected["D"])


def test_daily_kd_start():
    # 前 9 日最低 0、最高 100，第 9 日收 80 → RSV = 80
    closes = [50.0] * 8 + [80.0]
    highs = [100.0] + [60.0] * 8
    lows = [0.0] + [40.0] * 8
    out = t.kd(pd.Series(highs), pd.Series(lows), pd.Series(closes))
    assert out["K"].iloc[:8].isna().all()
    assert round(out["K"].iloc[8], 2) == 60.00
    assert round(out["D"].iloc[8], 2) == 53.33


def test_daily_kd_flat_rsv_50():
    closes = [10.0] * 9
    out = t.kd(pd.Series(closes), pd.Series(closes), pd.Series(closes))
    assert out["K"].iloc[8] == pytest.approx(50.0)  # RSV = 50，K = 2/3×50 + 1/3×50


# ---- 5.4 週 K 與週 KD ----


def test_weekly_bar_synthesis():
    df = pd.DataFrame(
        {
            "date": [date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2)],
            "open": [100.0, 104, 107],
            "high": [105.0, 108, 107],
            "low": [99.0, 103, 101],
            "close": [104.0, 107, 102],
            "volume": [1.0, 2, 3],
        }
    )
    bars = t.weekly_bars(df, datetime(2026, 12, 9, tzinfo=TAIPEI))
    b = bars.iloc[0]
    assert (b["open"], b["high"], b["low"], b["close"], b["volume"]) == (100, 108, 99, 102, 6)
    assert not b["incomplete"]


def test_weekly_incomplete_wednesday_evening():
    df = frame_of([10.0, 11.0, 12.0])  # 2026-01-05（一）～ 01-07（三）
    bars = t.weekly_bars(df, datetime(2026, 1, 7, 21, tzinfo=TAIPEI))
    assert len(bars) == 1 and bars.iloc[0]["incomplete"]


def test_weekly_friday_holiday_run_on_saturday_is_complete():
    df = frame_of([10.0, 11.0, 12.0, 13.0])  # 一～四，星期五休市
    bars = t.weekly_bars(df, datetime(2026, 1, 10, 10, tzinfo=TAIPEI))
    assert not bars.iloc[0]["incomplete"]


def test_weekly_matches_expected(prices):
    exp = pd.read_csv(FIXTURES / "expected_weekly.csv")
    bars = t.weekly_indicators(prices, datetime(2026, 12, 31, tzinfo=TAIPEI))
    assert [str(w) for w in bars["week"]] == list(exp["week"])
    for col in ("open", "high", "low", "close", "volume"):
        assert np.allclose(bars[col].to_numpy(dtype=float), exp[col].to_numpy(dtype=float))
    assert_matches(bars["K"], exp["K"])
    assert_matches(bars["D"], exp["D"])
    # 2026-02-16 那一週只有 3 個交易日
    assert int(exp.loc[exp["week"] == "2026-02-16", "days"].iloc[0]) == 3


def test_weekly_kd_starts_at_week_9():
    closes = [float(10 + i) for i in range(12 * 5)]
    bars = t.weekly_indicators(frame_of(closes), datetime(2027, 1, 1, tzinfo=TAIPEI))
    assert len(bars) == 12
    assert bars["K"].iloc[:8].isna().all() and not pd.isna(bars["K"].iloc[8])


# ---- 5.5 MACD ----


def test_macd_matches_expected(daily, expected):
    assert_matches(daily["DIF"], expected["DIF"])
    assert_matches(daily["DEA"], expected["DEA"])


def test_macd_start_points():
    s = pd.Series(np.linspace(10, 50, 40))
    e12, e26 = t.ema(s, 12), t.ema(s, 26)
    out = t.macd(s)
    assert e12.first_valid_index() == 11  # 第 12 日
    assert e26.first_valid_index() == 25
    assert out["DIF"].first_valid_index() == 25  # 第 26 日
    assert out["DEA"].first_valid_index() == 33  # 第 34 日
    assert out["OSC"].first_valid_index() == 33
    assert e12.iloc[11] == pytest.approx(s.iloc[:12].mean())


# ---- 5.6 RSI ----


def test_rsi_matches_expected(daily, expected):
    assert_matches(daily["RSI6"], expected["RSI6"])
    assert_matches(daily["RSI12"], expected["RSI12"])


def test_rsi_start_points():
    s = pd.Series(np.sin(np.arange(20)) + 10)
    assert t.rsi(s, 6).first_valid_index() == 6  # 第 7 日
    assert t.rsi(s, 12).first_valid_index() == 12  # 第 13 日


def test_rsi_all_up_is_100():
    s = pd.Series([10.0, 11, 12, 13, 14, 15, 16])
    assert round(t.rsi(s, 6).iloc[6], 2) == 100.00


def test_rsi_flat_is_50():
    assert t.rsi(pd.Series([10.0] * 7), 6).iloc[6] == 50.0


# ---- 5.7 前高前低與乖離 ----


def test_high_low_latest_date_on_tie():
    df = frame_of([1000.0, 900, 1100, 950, 1100, 980])
    hl = t.high_low(df, 60)
    assert hl.high == 1100 and hl.high_date == df["date"].iloc[4]
    assert hl.actual_days == 6


def test_high_low_insufficient_days(prices):
    hl = t.high_low(prices.head(150), 240)
    assert hl.days == 240 and hl.actual_days == 150


def test_high_low_windows(prices):
    for n in (20, 60, 240):
        hl = t.high_low(prices, n)
        w = prices.tail(n)
        assert hl.high == w["high"].max() and hl.low == w["low"].min()


def test_bias():
    assert t.bias(110, 100) == 10.00
    assert t.bias(110, None) is None
    assert t.bias(110, float("nan")) is None


# ---- 5.8 成交量分布 ----


def test_volume_profile_single_day_split():
    # 區間 100～120 分 20 格，每格寬 1；某日 100～104 成交 4,000 股
    df = pd.DataFrame(
        {"date": [date(2026, 1, 5), date(2026, 1, 6)], "high": [104.0, 120.0], "low": [100.0, 120.0], "volume": [4000.0, 0.0]}
    )
    vp = t.volume_profile(df)
    assert list(vp.bins["volume"].iloc[:4]) == [1000.0] * 4
    assert vp.bins["volume"].iloc[4:].sum() == 0


def test_volume_profile_flat_day():
    df = pd.DataFrame(
        {"date": [date(2026, 1, 5), date(2026, 1, 6)], "high": [60.0, 50.0], "low": [40.0, 50.0], "volume": [0.0, 500.0]}
    )
    vp = t.volume_profile(df)
    bin_ = vp.bins[(vp.bins["low"] <= 50) & (vp.bins["high"] > 50)]
    assert bin_["volume"].iloc[0] == 500.0


def test_volume_profile_totals_and_top3(prices):
    vp = t.volume_profile(prices)
    assert vp.days == 120
    assert len(vp.bins) == 20
    assert vp.bins["volume"].sum() == pytest.approx(prices.tail(120)["volume"].sum())
    assert len(vp.top) == 3
    assert vp.top["volume"].iloc[0] == vp.bins["volume"].max()
