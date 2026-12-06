from datetime import date, timedelta

import pandas as pd
import pytest

from stock_report.data.models import SourceMeta
from stock_report.data.twse import SectorCloses, _parse_taiex
from stock_report.metrics import market_context as mc
from twse_helpers import load_fixture

BASE = date(2026, 12, 4)


@pytest.fixture(scope="module")
def taiex() -> pd.DataFrame:
    frames = [_parse_taiex(load_fixture(f"taiex_{ym}.json"), 0, 0) for ym in
              ("202606", "202607", "202608", "202609", "202610", "202611", "202612")]
    return pd.concat(frames, ignore_index=True)


def sector(closes: dict, reasons: dict | None = None) -> SectorCloses:
    return SectorCloses("半導體類指數", closes, reasons or {}, SourceMeta("x"))


def frame(rows) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["date", "close"])


# ---- 3.1 對照表 ----


def test_sector_map_complete():
    expected = {
        "01": "水泥類指數", "02": "食品類指數", "03": "塑膠類指數", "04": "紡織纖維類指數", "05": "電機機械類指數",
        "06": "電器電纜類指數", "08": "玻璃陶瓷類指數", "09": "造紙類指數", "10": "鋼鐵類指數", "11": "橡膠類指數",
        "12": "汽車類指數", "14": "建材營造類指數", "15": "航運類指數", "16": "觀光餐旅類指數", "17": "金融保險類指數",
        "18": "貿易百貨類指數", "20": "其他類指數", "21": "化學類指數", "22": "生技醫療類指數", "23": "油電燃氣類指數",
        "24": "半導體類指數", "25": "電腦及週邊設備類指數", "26": "光電類指數", "27": "通信網路類指數",
        "28": "電子零組件類指數", "29": "電子通路類指數", "30": "資訊服務類指數", "31": "其他電子類指數",
        "35": "綠能環保類指數", "36": "數位雲端類指數", "37": "運動休閒類指數", "38": "居家生活類指數",
    }
    assert mc.SECTOR_INDEX == expected and len(expected) == 32


@pytest.mark.parametrize("code", ["19", "32", "33", "91", "99"])
def test_sector_map_unmapped(code):
    assert mc.sector_index_for(code) is None


def test_sector_map_no_merged_categories():
    merged = {"電子工業類指數", "化學生技醫療類指數", "水泥窯製類指數", "塑膠化工類指數", "機電類指數"}
    assert not merged & set(mc.SECTOR_INDEX.values())


def test_sector_map_names_exist_in_mi_index():
    rows = load_fixture("mi_index_20261204.json")["tables"][0]["data"]
    names = {r[0] for r in rows}
    assert set(mc.SECTOR_INDEX.values()) <= names


# ---- 3.2 交易日 ----


def test_trading_dates_fifth(taiex):
    cal = mc.trading_dates(taiex, BASE)
    assert cal[0] == BASE
    assert cal[5] == date(2026, 11, 27)
    assert mc.target_dates(cal) == {5: date(2026, 11, 27), 20: date(2026, 11, 6), 60: date(2026, 9, 4), 120: date(2026, 6, 10)}


def test_base_date_missing_returns_none(taiex):
    stock = frame([(BASE, 100.0)])
    assert mc.period_returns(stock, taiex, None, date(2026, 12, 5)) is None  # 星期六


def test_insufficient_dates():
    taiex = frame([(date(2026, 12, d), 100.0 + d) for d in (1, 2, 3, 4)])
    ctx = mc.period_returns(frame([(BASE, 10.0)]), taiex, None, BASE)
    row5 = ctx.rows[0]
    assert row5.market is None and "實際 3 日" in row5.notes[0]


# ---- 3.3 漲跌幅與相對差距 ----


def test_market_5_day_return():
    days = [date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), BASE]
    taiex = frame([(d, 41500.0 if d == days[0] else 41000.0) for d in days[:-1]] + [(BASE, 40963.46)])
    ctx = mc.period_returns(frame([(BASE, 1.0)]), taiex, None, BASE)
    assert ctx.rows[0].target_date == date(2026, 11, 27)
    assert ctx.rows[0].market == -1.29


def test_stock_suspended_on_target_day():
    cal = [date(2026, 11, 5), date(2026, 11, 6)] + [date(2026, 11, 9 + i) for i in range(20)]
    taiex = frame([(d, 100.0) for d in cal])
    base = cal[-1]
    stock = frame([(d, 50.0) for d in cal if d != date(2026, 11, 6)] + [(date(2026, 11, 6), None)])
    stock = stock.sort_values("date")
    ctx = mc.period_returns(stock, taiex, None, base)
    row20 = next(r for r in ctx.rows if r.days == 20)
    assert row20.target_date == date(2026, 11, 6)
    assert row20.stock_date_used == date(2026, 11, 5)
    assert "個股採用 2026-11-05 收盤" in row20.notes


def test_vs_market():
    cal = [date(2026, 11, 1) + timedelta(days=i) for i in range(21)]
    taiex = frame([(d, 100.0) for d in cal[:-1]] + [(cal[-1], 102.30)])
    stock = frame([(d, 100.0) for d in cal[:-1]] + [(cal[-1], 108.50)])
    ctx = mc.period_returns(stock, taiex, None, cal[-1])
    row20 = next(r for r in ctx.rows if r.days == 20)
    assert (row20.stock, row20.market, row20.vs_market) == (8.5, 2.3, 6.2)


def test_sector_one_day_failed(taiex):
    stock = frame([(d, 100.0) for d in mc.trading_dates(taiex, BASE)][::-1])
    closes = {BASE: 1408.71, date(2026, 11, 27): 1344.32, date(2026, 11, 6): 1328.81, date(2026, 9, 4): 1548.79,
              date(2026, 6, 10): None}
    ctx = mc.period_returns(stock, taiex, sector(closes, {date(2026, 6, 10): "連線失敗：ConnectError"}), BASE)
    row120 = next(r for r in ctx.rows if r.days == 120)
    assert row120.sector is None and row120.vs_sector is None
    assert any("連線失敗" in n for n in row120.notes)
    row5 = ctx.rows[0]
    assert row5.sector == round((1408.71 - 1344.32) / 1344.32 * 100, 2)
    assert row5.vs_sector == round(row5.stock - row5.sector, 2)


def test_no_sector_only_market(taiex):
    stock = frame([(d, 100.0) for d in mc.trading_dates(taiex, BASE)][::-1])
    ctx = mc.period_returns(stock, taiex, None, BASE)
    assert ctx.sector_name is None
    assert all(r.sector is None and r.vs_sector is None and r.market is not None for r in ctx.rows)


def test_partial_taiex_marks_long_periods_insufficient(taiex):
    short = taiex[taiex["date"] >= date(2026, 10, 1)]
    stock = frame([(d, 100.0) for d in mc.trading_dates(short, BASE)][::-1])
    ctx = mc.period_returns(stock, short, None, BASE)
    by_days = {r.days: r for r in ctx.rows}
    assert by_days[5].market is not None and by_days[20].market is not None
    assert by_days[120].market is None and "交易日數不足" in by_days[120].notes[0]
