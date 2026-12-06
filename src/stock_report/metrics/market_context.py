"""大盤與類股對照。公式見 openspec/specs/market-context/spec.md。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from stock_report.data.twse import SectorCloses
from stock_report.metrics.fundamentals import growth_pct
from stock_report.numbers import to_float

PERIODS = (5, 20, 60, 120)
NO_SECTOR_NOTE = "此產業別無對應類股指數"

# 產業別代碼 → 類股指數名稱。合併類別（電子工業類、化學生技醫療類、水泥窯製類、塑膠化工類、機電類）不使用。
SECTOR_INDEX = {
    "01": "水泥類指數", "02": "食品類指數", "03": "塑膠類指數", "04": "紡織纖維類指數", "05": "電機機械類指數",
    "06": "電器電纜類指數", "08": "玻璃陶瓷類指數", "09": "造紙類指數", "10": "鋼鐵類指數", "11": "橡膠類指數",
    "12": "汽車類指數", "14": "建材營造類指數", "15": "航運類指數", "16": "觀光餐旅類指數", "17": "金融保險類指數",
    "18": "貿易百貨類指數", "20": "其他類指數", "21": "化學類指數", "22": "生技醫療類指數", "23": "油電燃氣類指數",
    "24": "半導體類指數", "25": "電腦及週邊設備類指數", "26": "光電類指數", "27": "通信網路類指數",
    "28": "電子零組件類指數", "29": "電子通路類指數", "30": "資訊服務類指數", "31": "其他電子類指數",
    "35": "綠能環保類指數", "36": "數位雲端類指數", "37": "運動休閒類指數", "38": "居家生活類指數",
}


def sector_index_for(industry_code: str) -> str | None:
    """不在對照表中的產業別（例如 19、32、33、91）回傳 None，不猜測相近類股。"""
    return SECTOR_INDEX.get(industry_code)


def trading_dates(taiex: pd.DataFrame, base_date: date) -> list[date]:
    """以加權指數為交易日曆：日期 ≤ 報告基準日且有收盤，由新到舊；第 N 個元素即往前第 N 個交易日。"""
    have = taiex[taiex["close"].notna() & (taiex["date"] <= base_date)]["date"]
    return sorted(have, reverse=True)


def target_dates(calendar: list[date]) -> dict[int, date | None]:
    """往前第 N 個交易日；日期不足時為 None。"""
    return {n: calendar[n] if len(calendar) > n else None for n in PERIODS}


@dataclass
class ReturnRow:
    days: int
    target_date: date | None
    stock: float | None
    market: float | None
    sector: float | None
    vs_market: float | None
    vs_sector: float | None
    stock_date_used: date | None = None  # 個股在目標日無成交時，實際採用的收盤日期
    notes: list[str] = field(default_factory=list)


@dataclass
class MarketContext:
    base_date: date
    sector_name: str | None
    rows: list[ReturnRow]
    calendar_days: int


def _close_on_or_before(stock: pd.DataFrame, d: date) -> tuple[float | None, date | None]:
    have = stock[(stock["date"] <= d) & stock["close"].notna()]
    if have.empty:
        return None, None
    row = have.iloc[-1]
    return to_float(row["close"]), row["date"]


def _diff(a: float | None, b: float | None) -> float | None:
    """以已四捨五入的漲跌幅相減，讓報告上的數字可以直接相減驗算。"""
    return None if a is None or b is None else round(a - b, 2)


def period_returns(
    stock: pd.DataFrame, taiex: pd.DataFrame, sector: SectorCloses | None, base_date: date
) -> MarketContext | None:
    """個股、大盤、類股在 5／20／60／120 日的漲跌幅與相對差距。加權指數沒有報告基準日時回傳 None。"""
    calendar = trading_dates(taiex, base_date)
    if not calendar or calendar[0] != base_date:
        return None
    index_close = dict(zip(taiex["date"], taiex["close"].map(to_float)))
    stock_base, _ = _close_on_or_before(stock, base_date)
    sector_base = sector.closes.get(base_date) if sector else None
    rows = []
    for n, d in target_dates(calendar).items():
        if d is None:
            rows.append(ReturnRow(n, None, None, None, None, None, None, notes=[f"交易日數不足（實際 {len(calendar) - 1} 日）"]))
            continue
        notes = []
        past, used = _close_on_or_before(stock, d)
        if used is None:
            notes.append("個股在該日之前沒有成交資料")
        elif used != d:
            notes.append(f"個股採用 {used} 收盤")
        stock_ret = growth_pct(stock_base, past)
        market_ret = growth_pct(index_close.get(base_date), index_close.get(d))
        sector_ret = None
        if sector is not None:
            sector_ret = growth_pct(sector_base, sector.closes.get(d))
            for missing in (base_date, d):
                if missing in sector.reasons:
                    notes.append(f"類股 {missing}：{sector.reasons[missing]}")
        rows.append(
            ReturnRow(
                days=n,
                target_date=d,
                stock=stock_ret,
                market=market_ret,
                sector=sector_ret,
                vs_market=_diff(stock_ret, market_ret),
                vs_sector=_diff(stock_ret, sector_ret),
                stock_date_used=used if used != d else None,
                notes=notes,
            )
        )
    return MarketContext(base_date, sector.index_name if sector else None, rows, len(calendar) - 1)
