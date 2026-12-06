from datetime import date

import pandas as pd
import pytest

from finmind_helpers import load
from stock_report.metrics import chips as c

D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)


def inst(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["date", "name", "buy", "sell"])
    df[["buy", "sell"]] = df[["buy", "sell"]].astype("Int64")
    return df


# ---- 6.1 分類與張數 ----


def test_foreign_merged():
    r = c.classify(inst([(D1, "Foreign_Investor", 1_000_000, 0), (D1, "Foreign_Dealer_Self", 0, 10_000)]))
    assert r.daily.iloc[0]["外資"] == 990_000


def test_dealer_not_double_counted():
    r = c.classify(inst([(D1, "Dealer", 500, 0), (D1, "Dealer_self", 300, 0), (D1, "Dealer_Hedging", 200, 0)]))
    assert r.daily.iloc[0]["自營商"] == 500


def test_dealer_total_only():
    r = c.classify(inst([(D1, "Dealer", 700, 100)]))
    assert r.daily.iloc[0]["自營商"] == 600


def test_unknown_name_disclosed_not_merged():
    r = c.classify(inst([(D1, "Investment_Trust", 1000, 0), (D1, "New_Category", 5000, 0)]))
    assert r.unknown_names == ["New_Category"]
    assert r.daily.iloc[0]["合計"] == 1000


def test_lots():
    assert c.to_lots(1_500_400 - 300_000) == 1200
    assert c.to_lots(-1_500) == -2
    assert c.to_lots(1_499) == 1


def test_real_fixture_classifies():
    frame = pd.DataFrame(load("TaiwanStockInstitutionalInvestorsBuySell_2330.json")["data"])
    frame["date"] = frame["date"].map(date.fromisoformat)
    r = c.classify(frame)
    assert r.unknown_names == []
    row = r.daily[r.daily["date"] == date(2026, 12, 3)].iloc[0]
    assert row["外資"] == 16_297_950 - 16_953_777
    assert row["自營商"] == (106_000 - 65_000) + (175_161 - 157_411)


# ---- 6.2 推估金額、累計、連續天數 ----


def daily_of(values, group="外資", closes=None):
    n = len(values)
    dates = [date(2026, 11, 20 + i) for i in range(n)]
    daily = pd.DataFrame({"date": dates, "外資": 0.0, "投信": 0.0, "自營商": 0.0})
    daily[group] = [float(v) for v in values]
    daily["合計"] = daily["外資"] + daily["投信"] + daily["自營商"]
    prices = pd.DataFrame({"date": dates, "close": closes or [1000.0] * n})
    return c.with_amounts(daily, prices)


def test_estimated_amount():
    d = daily_of([2_000_000])
    assert d.iloc[0]["外資_金額"] == 2_000_000_000  # 20 億元


def test_amount_missing_when_close_missing():
    d = daily_of([1000, 2000], closes=[100.0, float("nan")])
    assert pd.isna(d.iloc[1]["外資_金額"])
    assert c.cumulative(d, 5).amount["外資"] is None


def test_cumulative_5():
    d = daily_of([100_000, -50_000, 200_000, 0, 30_000])
    cum = c.cumulative(d, 5)
    assert cum.lots["外資"] == 280 and cum.actual_days == 5


def test_sum_shares_before_rounding():
    d = daily_of([1_400] * 5, group="投信")
    assert c.cumulative(d, 5).lots["投信"] == 7


def test_cumulative_insufficient_days():
    cum = c.cumulative(daily_of([1000] * 3), 60)
    assert cum.actual_days == 3


@pytest.mark.parametrize(
    "values,expected",
    [
        ([-2, 3, 5, 10], 3),  # 由舊到新；最新 3 日連買
        ([-20, 0, -10], -1),  # 遇到零中斷
        ([5, 0], 0),
        ([], 0),
    ],
)
def test_streak(values, expected):
    assert c.streak(pd.Series(values, dtype=float)) == expected


# ---- 6.3 融資融券 ----


def margin(rows) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["date", "margin_balance", "margin_limit", "short_balance"])


def test_margin_change_uses_today_balances():
    t = c.margin_table(margin([(date(2026, 11, 23), 40_997, 100_000, 10), (date(2026, 11, 24), 41_500, 100_000, 12)]))
    assert t.iloc[1]["margin_change"] == 503
    assert pd.isna(t.iloc[0]["margin_change"])


def test_daily_changes_sum_to_window_change():
    rows = [(date(2026, 11, 20 + i), 1000 + i * i * 7, 100_000, 50 + i) for i in range(8)]
    t = c.margin_table(margin(rows))
    mc = c.margin_change(t, 5)
    assert t["margin_change"].tail(5).sum() == mc.margin
    assert t["short_change"].tail(5).sum() == mc.short


def test_short_margin_ratio_and_usage():
    t = c.margin_table(margin([(D1, 12_000, 48_000, 600)]))
    assert t.iloc[0]["short_margin_ratio"] == 5.00
    assert t.iloc[0]["margin_usage"] == 25.00


def test_zero_margin_balance_ratio_missing():
    t = c.margin_table(margin([(D1, 0, 0, 600)]))
    assert pd.isna(t.iloc[0]["short_margin_ratio"])
    assert pd.isna(t.iloc[0]["margin_usage"])


# ---- 外資持股與借券賣出（add-fundamentals-extended） ----


def _frame(dataset: str):
    from finmind_helpers import fixture_for
    from stock_report.data.finmind import NORMALIZERS

    return NORMALIZERS[dataset](fixture_for(dataset, "2408")["data"])


def test_foreign_holding_both_ratios():
    from stock_report.data.finmind import SHAREHOLDING

    fh = c.foreign_holding(_frame(SHAREHOLDING), 3_450_205_894, date(2026, 12, 4))
    assert fh.date == date(2026, 12, 4)
    assert fh.ratio == 15.97 and fh.declare_date == date(2026, 5, 12)
    assert fh.estimated_ratio == 14.35


def test_foreign_holding_missing_shares_issued():
    from stock_report.data.finmind import SHAREHOLDING

    assert c.foreign_holding(_frame(SHAREHOLDING), None, None).estimated_ratio is None


def test_sbl_lots_2408():
    from stock_report.data.finmind import SHORT_SALE

    t = c.sbl_table(_frame(SHORT_SALE))
    assert t.iloc[-1]["sbl_lots"] == 92_889


def sbl(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["date", "sbl_balance", "short_balance"])
    return c.sbl_table(df.astype({"sbl_balance": "Int64", "short_balance": "Int64"}))


def test_sbl_daily_changes_sum_to_window():
    rows = [(date(2026, 11, 20 + i), 1_000_000 + i * i * 7_777, 50_000) for i in range(8)]
    t = sbl(rows)
    assert pd.isna(t.iloc[0]["sbl_change"])
    window = t["sbl_change"].tail(5).sum()
    assert window == t.iloc[-1]["sbl_balance"] - t.iloc[-6]["sbl_balance"]
    assert c.sbl_change(t, 5).lots == c.to_lots(window)


def test_sbl_change_insufficient_days():
    ch = c.sbl_change(sbl([(date(2026, 12, 1), 1000, 0), (date(2026, 12, 2), 3000, 0)]), 20)
    assert ch.actual_days == 1 and ch.lots == 2


def test_sbl_relative_2408():
    from stock_report.data.finmind import SHORT_SALE

    rel = c.sbl_relative(c.sbl_table(_frame(SHORT_SALE)), 3_450_205_894)
    assert rel.vs_short == 48.76
    assert rel.share_of_issued == 2.69


def test_sbl_relative_zero_short():
    rel = c.sbl_relative(sbl([(date(2026, 12, 1), 1000, 0)]), None)
    assert rel.vs_short is None and rel.vs_short_note == "無融券餘額"
    assert rel.share_of_issued is None
