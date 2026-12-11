"""基本面衍生數值。公式見 openspec/specs/fundamental-metrics/spec.md。"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd

from stock_report.dates import shift_month, years_before

# ---- 月營收 ----


def growth_pct(cur: float | None, base: float | None) -> float | None:
    """(cur − base) ÷ base × 100，四捨五入到小數 2 位；任一缺值或 base ≤ 0 時為 None。"""
    if cur is None or base is None or pd.isna(cur) or pd.isna(base) or base <= 0:
        return None
    return round((cur - base) / base * 100, 2)


def _shift(year: int, month: int, months: int) -> tuple[int, int]:
    """往前 months 個月。"""
    return shift_month(year, month, -months)


def revenue_table(frame: pd.DataFrame) -> pd.DataFrame:
    """以 revenue_year/revenue_month 歸類（不使用 date 欄位），計算月增率與年增率，由新到舊排列。"""
    by_month = {
        (int(r.revenue_year), int(r.revenue_month)): float(r.revenue)
        for r in frame.itertuples()
        if not pd.isna(r.revenue)
    }
    rows = []
    for (y, m), rev in by_month.items():
        rows.append(
            {
                "year": y,
                "month": m,
                "revenue": rev,
                "mom": growth_pct(rev, by_month.get(_shift(y, m, 1))),
                "yoy": growth_pct(rev, by_month.get(_shift(y, m, 12))),
                "has_last_year": _shift(y, m, 12) in by_month,
            }
        )
    out = pd.DataFrame(rows, columns=["year", "month", "revenue", "mom", "yoy", "has_last_year"])
    return out.sort_values(["year", "month"], ascending=False).reset_index(drop=True)


def _sum_months(by_month: dict, months: list[tuple[int, int]]) -> float | None:
    if any(k not in by_month for k in months):
        return None
    return sum(by_month[k] for k in months)


@dataclass
class CumulativeRevenue:
    latest_year: int
    latest_month: int
    ytd_yoy: float | None
    ttm_yoy: float | None


def cumulative_revenue(table: pd.DataFrame) -> CumulativeRevenue | None:
    """今年累計年增率與近 12 個月年增率；所需月份有缺漏時為缺值。"""
    if table.empty:
        return None
    by_month = {(int(r.year), int(r.month)): r.revenue for r in table.itertuples()}
    y, m = int(table.iloc[0]["year"]), int(table.iloc[0]["month"])
    this_ytd = _sum_months(by_month, [(y, i) for i in range(1, m + 1)])
    last_ytd = _sum_months(by_month, [(y - 1, i) for i in range(1, m + 1)])
    this_ttm = _sum_months(by_month, [_shift(y, m, i) for i in range(12)])
    last_ttm = _sum_months(by_month, [_shift(y, m, i) for i in range(12, 24)])
    return CumulativeRevenue(y, m, growth_pct(this_ytd, last_ytd), growth_pct(this_ttm, last_ttm))


# ---- 估值 ----


@dataclass
class ValuationStat:
    column: str
    latest: float | None
    latest_date: date | None
    minimum: float | None
    maximum: float | None
    median: float | None
    percentile: float | None
    days: int
    excluded_days: int
    start_date: date | None = None  # 區間內實際的資料起始日
    valid_start: date | None = None  # 區間內第一個有效交易日（排除的交易日不算）


def valuation_stat(frame: pd.DataFrame, column: str, exclude_zero: bool = False) -> ValuationStat:
    """最新值、區間最小／最大／中位數與歷史百分位；缺值的交易日排除，exclude_zero 時 ≤ 0 也排除，並記錄天數。"""
    df = frame.sort_values("date")
    values = df[column].astype("float64")
    invalid = values.isna() | ((values <= 0) if exclude_zero else False)
    valid = df.loc[~invalid, ["date", column]]
    excluded = int(invalid.sum())
    start = df["date"].iloc[0] if not df.empty else None
    if valid.empty:
        return ValuationStat(column, None, None, None, None, None, None, 0, excluded, start)
    series = valid[column].astype("float64")
    last_row = df.iloc[-1]
    latest_ok = not invalid.iloc[-1]
    latest = float(last_row[column]) if latest_ok else None
    pct = round(float((series <= latest).sum()) / len(series) * 100, 2) if latest_ok else None
    return ValuationStat(
        column=column,
        latest=latest,
        latest_date=last_row["date"],
        minimum=float(series.min()),
        maximum=float(series.max()),
        median=float(series.median()),
        percentile=pct,
        days=len(series),
        excluded_days=excluded,
        start_date=start,
        valid_start=valid["date"].iloc[0],
    )


VALUATION_WINDOWS = {"3y": 3, "10y": 10}
# 實際起始日晚於區間起點超過這個天數才標註資料不足；以內視為起點落在週末或連假
START_TOLERANCE_DAYS = 14


def start_is_late(start_date: date | None, window_start: date) -> bool:
    return start_date is not None and (start_date - window_start).days > START_TOLERANCE_DAYS


def window(frame: pd.DataFrame, base_date: date, years: int) -> pd.DataFrame:
    """基準日往前 years 年（含兩端）的資料列。"""
    start = years_before(base_date, years)
    return frame[frame["date"].map(lambda d: start <= d <= base_date)]


def valuation(frame: pd.DataFrame, base_date: date) -> dict[str, dict[str, ValuationStat]]:
    """本益比、股價淨值比、殖利率各自以近 3 年與近 10 年兩個區間統計；區間以報告基準日往前推。"""
    windows = {key: window(frame, base_date, n) for key, n in VALUATION_WINDOWS.items()}
    return {
        col: {key: valuation_stat(w, col, exclude_zero=(col == "PER")) for key, w in windows.items()}
        for col in ("PER", "PBR", "dividend_yield")
    }


# ---- 股利 ----

_ROC_YEAR = re.compile(r"^(\d{2,3})年")


def dividend_year(text: str) -> int | None:
    """股利所屬年度：民國 `113年第2季`／`104年` 轉西元，四位數西元年照用。"""
    s = str(text or "").strip()
    m = _ROC_YEAR.match(s)
    if m:
        return int(m.group(1)) + 1911
    m = re.match(r"^(\d{4})", s)
    return int(m.group(1)) if m else None


@dataclass
class DividendYear:
    year: int
    cash: float
    stock: float
    cash_ex_dates: list[date]
    stock_ex_dates: list[date]


def _amount(v: Any) -> float:
    """股利金額缺值（None、NaN、空字串）視為 0。"""
    if v is None or (isinstance(v, str) and not v.strip()):
        return 0.0
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if math.isnan(f) else f


def dividend_table(frame: pd.DataFrame, years: int = 10) -> list[DividendYear]:
    """依所屬年度合併多次配發：現金 = 盈餘配息 + 公積配息；股票 = 盈餘配股 + 公積配股。由新到舊取最近 years 個年度。"""
    groups: dict[int, DividendYear] = {}
    for r in frame.itertuples():
        y = dividend_year(r.year)
        if y is None:
            continue
        g = groups.setdefault(y, DividendYear(y, 0.0, 0.0, [], []))
        g.cash += _amount(r.CashEarningsDistribution) + _amount(r.CashStatutorySurplus)
        g.stock += _amount(r.StockEarningsDistribution) + _amount(r.StockStatutorySurplus)
        if isinstance(r.CashExDividendTradingDate, date):
            g.cash_ex_dates.append(r.CashExDividendTradingDate)
        if isinstance(r.StockExDividendTradingDate, date):
            g.stock_ex_dates.append(r.StockExDividendTradingDate)
    out = sorted(groups.values(), key=lambda g: g.year, reverse=True)[:years]
    for g in out:
        g.cash_ex_dates.sort()
        g.stock_ex_dates.sort()
    return out
