"""財報三表的整理與衍生比率。公式見 openspec/specs/financial-statements/spec.md。

輸入為 finmind 正規化後的寬表（一季一列）。金額單位為元。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import pandas as pd

from stock_report.dates import shift_month
from stock_report.metrics.fundamentals import growth_pct
from stock_report.numbers import to_float


class _NotApplicable:
    """依規格對該公司不適用的數值；和缺值 None 區分。"""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "NOT_APPLICABLE"


NOT_APPLICABLE = _NotApplicable()
FINANCIAL_NA_REASON = "不適用（金融保險業財報結構不同）"
CASH_TOLERANCE = 1000  # 財報以千元為單位，1,000 元以內視為四捨五入誤差

# 欄名：損益表的 EquityAttributableToOwnersOfParent 是歸屬母公司「淨利」，資產負債表的是「權益」，合併前改名
_INCOME_RENAME = {"EquityAttributableToOwnersOfParent": "ParentNetIncome"}
_BALANCE_RENAME = {"EquityAttributableToOwnersOfParent": "ParentEquity", "CashAndCashEquivalents": "Cash"}
_CASH_FLOW_RENAME = {
    "CashFlowsFromOperatingActivities": "OCF_cum",
    "PropertyAndPlantAndEquipment": "PPE_cum",
    "CashBalancesEndOfPeriod": "CashEnd",
}
_COLUMNS = [
    "Revenue", "GrossProfit", "OperatingIncome", "NetIncome", "ParentNetIncome", "EPS",
    "TotalAssets", "Liabilities", "CurrentAssets", "CurrentLiabilities", "Cash", "Inventories",
    "AccountsReceivableNet", "ParentEquity", "OCF_cum", "PPE_cum", "CashEnd",
]
# 季表中各數值依賴的科目，用來說明「財報無此科目」
_ITEM_STATEMENT = {
    "Revenue": "income", "GrossProfit": "income", "OperatingIncome": "income", "NetIncome": "income", "EPS": "income",
    "TotalAssets": "balance", "Liabilities": "balance", "CurrentAssets": "balance", "CurrentLiabilities": "balance",
    "Cash": "balance", "OCF_cum": "cash_flow", "PPE_cum": "cash_flow",
}
ITEM_LABELS = {
    "Revenue": "營業收入", "GrossProfit": "營業毛利", "OperatingIncome": "營業利益", "NetIncome": "稅後淨利",
    "EPS": "每股盈餘", "TotalAssets": "資產總額", "Liabilities": "負債總額", "CurrentAssets": "流動資產",
    "CurrentLiabilities": "流動負債", "Cash": "現金及約當現金", "OCF_cum": "營業現金流",
    "PPE_cum": "取得不動產、廠房及設備",
}
_FINANCIAL_NA_ITEMS = {"GrossProfit", "OperatingIncome", "CurrentAssets", "CurrentLiabilities", "OCF_cum", "PPE_cum"}


def pct(num: Any, den: Any) -> float | None:
    """num ÷ den × 100，四捨五入到小數 2 位；任一缺值或分母 ≤ 0 時為 None。"""
    n, d = to_float(num), to_float(den)
    if n is None or d is None or d <= 0:
        return None
    return round(n / d * 100, 2)


def quarter_of(d: date) -> int:
    return (d.month - 1) // 3 + 1


def quarter_end(year: int, quarter: int) -> date:
    month = quarter * 3
    y, m = shift_month(year, month, 1)
    return date(y, m, 1) - timedelta(days=1)


def prev_quarter_end(d: date, n: int = 1) -> date:
    """往前第 n 個季末。"""
    y, m = shift_month(d.year, d.month, -3 * n)
    return quarter_end(y, quarter_of(date(y, m, 1)))


def _frame(df: pd.DataFrame | None, rename: dict) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=list(rename.values())).rename_axis("date")
    return df.rename(columns=rename).set_index("date")


def quarterly(
    income: pd.DataFrame | None, balance: pd.DataFrame | None, cash_flow: pd.DataFrame | None
) -> pd.DataFrame:
    """合併三表成以季末日期為索引的表，並把現金流量表的累計值換算成單季值。

    無法取得的報表傳 None，對應欄位全為缺值。
    """
    merged = pd.concat(
        [_frame(income, _INCOME_RENAME), _frame(balance, _BALANCE_RENAME), _frame(cash_flow, _CASH_FLOW_RENAME)],
        axis=1,
    )
    merged = merged.reindex(columns=_COLUMNS).astype("float64").sort_index()
    merged.attrs["unavailable"] = {
        name for name, df in (("income", income), ("balance", balance), ("cash_flow", cash_flow)) if df is None or df.empty
    }
    merged["OCF"] = _single_quarter(merged["OCF_cum"])
    ppe = _single_quarter(merged["PPE_cum"])
    merged["Capex"] = -ppe  # 取得不動產、廠房及設備以負值表示支出
    merged["FCF"] = merged["OCF"] - merged["Capex"]
    return merged


def _single_quarter(cum: pd.Series) -> pd.Series:
    """第 1 季直接採用；第 2～4 季 = 本季累計 − 同年度上一季累計；上一季缺值時為缺值。"""
    out = {}
    for d, v in cum.items():
        if quarter_of(d) == 1:
            out[d] = v
            continue
        prev = prev_quarter_end(d)
        out[d] = v - cum[prev] if prev in cum.index else float("nan")
    return pd.Series(out, dtype="float64").reindex(cum.index)


# ---- 期末現金核對 ----


@dataclass
class CashMismatch:
    date: date
    cash_flow_end: float
    balance_sheet: float

    @property
    def difference(self) -> float:
        return self.cash_flow_end - self.balance_sheet


CASH_CHECK_NA_REASON = "期末現金核對不適用（現金流量表的現金定義與資產負債表不同）"


def cash_check(q: pd.DataFrame, is_financial: bool = False, quarters: int = 8) -> Any:
    """季表涵蓋的最近 quarters 季中，期末現金與資產負債表現金差額超過 1,000 元的季度。

    金融保險業兩表的現金定義不同，不比對，回傳 NOT_APPLICABLE。
    """
    if is_financial:
        return NOT_APPLICABLE
    end = latest_quarter(q)
    if end is None:
        return []
    out = []
    for i in range(quarters - 1, -1, -1):
        d = prev_quarter_end(end, i)
        cf, bs = _at(q, "CashEnd", d), _at(q, "Cash", d)
        if cf is not None and bs is not None and abs(cf - bs) > CASH_TOLERANCE:
            out.append(CashMismatch(d, cf, bs))
    return out


# ---- 合計 ----


def _sum(q: pd.DataFrame, col: str, dates: list[date]) -> float | None:
    """指定季度的合計；任一季缺值或季度不存在時為 None。"""
    total = 0.0
    for d in dates:
        if d not in q.index:
            return None
        v = to_float(q.at[d, col])
        if v is None:
            return None
        total += v
    return total


def quarters_total(q: pd.DataFrame, col: str, dates: list[date]) -> float | None:
    """指定季度的合計，供其他模組使用；任一季缺值或季度不存在時為 None。"""
    return _sum(q, col, dates)


def _at(q: pd.DataFrame, col: str, d: date) -> float | None:
    return to_float(q.at[d, col]) if d in q.index else None


def _avg(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else (a + b) / 2


def latest_quarter(q: pd.DataFrame) -> date | None:
    """三表中任一表有資料的最新季度；某一表無法取得時，其他表的欄位仍可計算。"""
    have = q.index[q[["Revenue", "TotalAssets", "OCF_cum"]].notna().any(axis=1)]
    return max(have) if len(have) else None


def _na(value: Any, item: str, is_financial: bool) -> Any:
    return NOT_APPLICABLE if is_financial and item in _FINANCIAL_NA_ITEMS else value


@dataclass
class Profitability:
    gross_margin: Any
    operating_margin: Any
    net_margin: float | None
    roe: float | None
    roa: float | None


def _profitability(q: pd.DataFrame, dates: list[date], end: date, start: date, is_financial: bool) -> Profitability:
    rev = _sum(q, "Revenue", dates)
    return Profitability(
        gross_margin=_na(pct(_sum(q, "GrossProfit", dates), rev), "GrossProfit", is_financial),
        operating_margin=_na(pct(_sum(q, "OperatingIncome", dates), rev), "OperatingIncome", is_financial),
        net_margin=pct(_sum(q, "NetIncome", dates), rev),
        roe=pct(_sum(q, "ParentNetIncome", dates), _avg(_at(q, "ParentEquity", end), _at(q, "ParentEquity", start))),
        roa=pct(_sum(q, "NetIncome", dates), _avg(_at(q, "TotalAssets", end), _at(q, "TotalAssets", start))),
    )


@dataclass
class Ttm:
    end_date: date
    quarters: list[date]
    profitability: Profitability
    ocf: Any
    capex: Any
    fcf: Any
    ocf_to_net_income: Any
    ocf_to_net_income_note: str | None = None


def ttm(q: pd.DataFrame, is_financial: bool = False) -> Ttm | None:
    """近 4 季：最新季度往前 4 個連續季度；平均值以最新季末與 4 季前季末計算。"""
    end = latest_quarter(q)
    if end is None:
        return None
    dates = [prev_quarter_end(end, i) for i in range(3, -1, -1)]
    start = prev_quarter_end(end, 4)
    ocf = _sum(q, "OCF", dates)
    capex = _sum(q, "Capex", dates)
    fcf = _sum(q, "FCF", dates)
    net = _sum(q, "NetIncome", dates)
    note = None
    if net is not None and net <= 0:
        ratio, note = None, "稅後淨利非正值，不適用"
    else:
        ratio = None if ocf is None or net is None else round(ocf / net, 2)
    return Ttm(
        end_date=end,
        quarters=dates,
        profitability=_profitability(q, dates, end, start, is_financial),
        ocf=_na(ocf, "OCF_cum", is_financial),
        capex=_na(capex, "PPE_cum", is_financial),
        fcf=_na(fcf, "OCF_cum", is_financial),
        ocf_to_net_income=_na(ratio, "OCF_cum", is_financial),
        ocf_to_net_income_note=None if is_financial else note,
    )


@dataclass
class AnnualRow:
    year: int
    profitability: Profitability
    eps: float | None


@dataclass
class Annual:
    rows: list[AnnualRow]
    first_year: int | None


def annual(q: pd.DataFrame, is_financial: bool = False, years: int = 10) -> Annual:
    """完整年度（4 季損益都有）由新到舊，最多 years 年；當年度未滿 4 季不列入。"""
    have = set(q.index[q["Revenue"].notna()])
    complete = sorted({d.year for d in have if all(quarter_end(d.year, k) in have for k in (1, 2, 3, 4))}, reverse=True)
    rows = []
    for y in complete[:years]:
        dates = [quarter_end(y, k) for k in (1, 2, 3, 4)]
        rows.append(
            AnnualRow(
                year=y,
                profitability=_profitability(q, dates, quarter_end(y, 4), quarter_end(y - 1, 4), is_financial),
                eps=_sum(q, "EPS", dates),
            )
        )
    return Annual(rows=rows, first_year=rows[-1].year if rows else None)


# ---- 季表與財務結構 ----


@dataclass
class Structure:
    debt_ratio: float | None
    current_ratio: Any
    cash_to_assets: float | None


def structure(q: pd.DataFrame, d: date, is_financial: bool = False) -> Structure:
    return Structure(
        debt_ratio=pct(_at(q, "Liabilities", d), _at(q, "TotalAssets", d)),
        current_ratio=_na(pct(_at(q, "CurrentAssets", d), _at(q, "CurrentLiabilities", d)), "CurrentAssets", is_financial),
        cash_to_assets=pct(_at(q, "Cash", d), _at(q, "TotalAssets", d)),
    )


@dataclass
class QuarterRow:
    date: date
    revenue: float | None
    eps: float | None
    margins: Profitability
    structure: Structure
    ocf: Any
    capex: Any
    fcf: Any
    missing_items: list[str] = field(default_factory=list)


def quarter_table(q: pd.DataFrame, is_financial: bool = False, n: int = 8) -> list[QuarterRow]:
    """最近 n 季，由新到舊。missing_items 列出該季財報沒有的科目（金融業不適用的科目不列）。"""
    end = latest_quarter(q)
    if end is None:
        return []
    rows = []
    for i in range(n):
        d = prev_quarter_end(end, i)
        if d not in q.index:
            continue
        rev = _at(q, "Revenue", d)
        margins = Profitability(
            gross_margin=_na(pct(_at(q, "GrossProfit", d), rev), "GrossProfit", is_financial),
            operating_margin=_na(pct(_at(q, "OperatingIncome", d), rev), "OperatingIncome", is_financial),
            net_margin=pct(_at(q, "NetIncome", d), rev),
            roe=None,
            roa=None,
        )
        unavailable = q.attrs.get("unavailable", set())
        missing = [
            label
            for col, label in ITEM_LABELS.items()
            if _at(q, col, d) is None
            and not (is_financial and col in _FINANCIAL_NA_ITEMS)
            and _ITEM_STATEMENT[col] not in unavailable  # 整張表無法取得時另行標示，不算「財報無此科目」
        ]
        rows.append(
            QuarterRow(
                date=d,
                revenue=rev,
                eps=_at(q, "EPS", d),
                margins=margins,
                structure=structure(q, d, is_financial),
                ocf=_na(_at(q, "OCF", d), "OCF_cum", is_financial),
                capex=_na(_at(q, "Capex", d), "PPE_cum", is_financial),
                fcf=_na(_at(q, "FCF", d), "OCF_cum", is_financial),
                missing_items=missing,
            )
        )
    return rows


# ---- 存貨與應收帳款 ----


@dataclass
class WorkingCapitalItem:
    label: str
    latest: Any
    qoq: Any
    yoy: Any


def working_capital(q: pd.DataFrame, is_financial: bool = False) -> list[WorkingCapitalItem]:
    """存貨與應收帳款淨額：最新季末值、季增率、年增率（對 4 季前季末）。"""
    end = latest_quarter(q)
    out = []
    for col, label in (("Inventories", "存貨"), ("AccountsReceivableNet", "應收帳款淨額")):
        if is_financial:
            out.append(WorkingCapitalItem(label, NOT_APPLICABLE, NOT_APPLICABLE, NOT_APPLICABLE))
            continue
        if end is None:
            out.append(WorkingCapitalItem(label, None, None, None))
            continue
        cur = _at(q, col, end)
        out.append(
            WorkingCapitalItem(
                label,
                cur,
                growth_pct(cur, _at(q, col, prev_quarter_end(end))),
                growth_pct(cur, _at(q, col, prev_quarter_end(end, 4))),
            )
        )
    return out
