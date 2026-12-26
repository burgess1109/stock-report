"""全市場篩選：初篩、第二段指標、分數與排序。規則見 openspec/specs/stock-screener/spec.md。

輸入為正規化後的資料；第二段的指標重用個股報告的公式函式（financial_statements、fundamentals），不另寫一套。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from statistics import median
from typing import Any

import pandas as pd

from stock_report.data.twse import ListedCompany
from stock_report.dates import shift_month, years_before
from stock_report.metrics import financial_statements, fundamentals
from stock_report.metrics.screen_config import ScreenConfig
from stock_report.numbers import to_float

# 固定參數；報告的篩選說明直接列出這個字典。可由設定檔調整的項目見 screen_config
EXCLUDED_INDUSTRIES = {"17": "金融保險業", "91": "存託憑證"}
PARAMS: dict[str, Any] = {
    "turnover_days": 20,
    "min_turnover": 10_000_000,  # 元，近 turnover_days 日成交金額中位數
    "min_industry_size": 5,
    "max_scored": 40,  # 第二段評分達此家數即停止
    "max_checked": 80,  # 第二段最多檢查家數
    "min_roe": 8.0,
    "max_roe": 20.0,
    "min_ocf_to_profit": 0.5,
    "min_valuation_years": 3,
    "min_valuation_days": 600,  # 近 10 年區間內本益比、股價淨值比各自大於 0 的交易日數
    "partial_quality_cap": 50.0,  # 近 3 個完整年度不齊全時的品質分數上限
    "margin_change_range": 5.0,  # 百分點，±5 對應 0～100 分
    "revenue_yoy_range": 20.0,  # %，±20 對應 0～100 分
    "weights": {"估值": 0.5, "品質": 0.25, "趨勢": 0.25},
    "trend_floor": 30.0,  # 趨勢分數低於此值時套用總分上限
    "cap_at_zero": 50.0,  # 趨勢分數 0 時的總分上限
    "max_debt_ratio": 60.0,  # 風險標記：負債比偏高
    "roe_drop": -5.0,  # 風險標記：ROE 下降（百分點）
    "ni_to_oi": 1.2,  # 風險標記：業外收益占比高
    "long_run_gap": 15.0,  # 風險標記：獲利高於長期水準（近 4 季 ROE − 近 3 年平均，百分點）
    "low_liquidity_turnover": 20_000_000,  # 元，風險等級：成交金額中位數（四捨五入到萬元）低於此值為「中」
}


def cap_at_floor() -> float:
    """估值與品質都是 100、趨勢分數等於 trend_floor 時的總分；每次由 PARAMS 計算，使上限在 trend_floor 連續銜接。"""
    w = PARAMS["weights"]
    return 100 * w["估值"] + 100 * w["品質"] + PARAMS["trend_floor"] * w["趨勢"]


def cap_span() -> float:
    return cap_at_floor() - PARAMS["cap_at_zero"]


def param_labels() -> list[tuple[str, str]]:
    """報告列出的全部參數；由 PARAMS 產生，參數改變時文字跟著改變。"""
    return [
        ("排除的產業別", "、".join(f"{v}（{k}）" for k, v in EXCLUDED_INDUSTRIES.items())),
        ("成交金額門檻", f"近 {PARAMS['turnover_days']} 個交易日成交金額中位數 ≥ {PARAMS['min_turnover'] / 1e4:,.0f} 萬元，查無或停牌日以 0 計"),
        ("產業中位數最少家數", f"本益比、股價淨值比各自 {PARAMS['min_industry_size']} 家，不足時該指標改用全市場中位數"),
        ("第二段檢查", f"依相對估值逐家檢查，評分達 {PARAMS['max_scored']} 家或已檢查 {PARAMS['max_checked']} 家即停止"),
        ("估值歷史下限", f"本益比與股價淨值比各自至少 {PARAMS['min_valuation_years']} 年（容許 {fundamentals.START_TOLERANCE_DAYS} 日），"
         f"且近 10 年有效交易日 ≥ {PARAMS['min_valuation_days']} 日，不足時未評分"),
        ("估值百分位區間", f"本益比、股價淨值比各自近 {fundamentals.VALUATION_WINDOWS['10y']} 年，排除 ≤ 0 或缺值的交易日"),
        ("近 4 季營業利益、稅後淨利", "皆 > 0"),
        ("ROE 門檻", f"近 4 季 ROE ≥ {PARAMS['min_roe']:g}%"),
        ("現金流品質門檻", f"近 4 季營業現金流 ÷ max(營業利益, 稅後淨利) ≥ {PARAMS['min_ocf_to_profit']:g}"),
        ("品質用 ROE", "min(近 4 季 ROE, 近 3 個完整年度中已有年度的 ROE 平均)；沒有完整年度時只用近 4 季"),
        ("品質分數上限", f"近 3 個完整年度不齊全時 {PARAMS['partial_quality_cap']:g} 分"),
        ("品質分數範圍", f"品質用 ROE {PARAMS['min_roe']:g}% 對應 0 分、{PARAMS['max_roe']:g}% 以上對應 100 分"),
        ("毛利率、營業費用率變化範圍", f"−{PARAMS['margin_change_range']:g}～+{PARAMS['margin_change_range']:g} 個百分點對應 0～100 分（營業費用率下降得分較高）"),
        ("近 3 個月營收年增率範圍", f"−{PARAMS['revenue_yoy_range']:g}%～+{PARAMS['revenue_yoy_range']:g}% 對應 0～100 分"),
        ("權重", "、".join(f"{k} {v:.0%}" for k, v in PARAMS["weights"].items())),
        ("價值陷阱上限", f"趨勢分數 < {PARAMS['trend_floor']:g} 時，總分上限 = {PARAMS['cap_at_zero']:g} + {cap_span():g} × "
         f"(趨勢分數 ÷ {PARAMS['trend_floor']:g})³"),
        ("風險標記門檻", f"負債比率 > {PARAMS['max_debt_ratio']:g}%；ROE 變化 ≤ {PARAMS['roe_drop']:g} 個百分點；"
         f"稅後淨利 ÷ 營業利益 ≥ {PARAMS['ni_to_oi']:g}；近 4 季自由現金流 ≤ 0；"
         f"近 4 季 ROE − 近 3 年平均 ≥ {PARAMS['long_run_gap']:g} 個百分點"),
        ("風險等級", f"高：2 個以上風險標記成立；中：1 個標記成立、有標記無法判斷，或近 {PARAMS['turnover_days']} 日成交金額中位數 < "
         f"{PARAMS['low_liquidity_turnover'] / 1e4:,.0f} 萬元；低：以上皆非"),
    ]

NO_PER = "無本益比"
NO_PBR = "無股價淨值比"
LOW_TURNOVER = "成交金額不足"
OPERATING_LOSS = "本業虧損"
NO_OPERATING_INCOME = "營業利益缺值"
NO_INCOME = "查無一般業損益表"
NOT_CHEAP = "估值未低於中位數"
# 使用者篩選條件（設定檔）；只有設定了對應項目時才檢查
INDUSTRY_FILTERED = "產業別不在設定範圍"
NO_PRICE = "查無股價"
PRICE_OUT_OF_RANGE = "股價不在設定範圍"
PER_ABOVE_MAX = "本益比高於上限"
LOW_YIELD = "殖利率未達門檻"
USER_REASONS = (INDUSTRY_FILTERED, NO_PRICE, PRICE_OUT_OF_RANGE, PER_ABOVE_MAX, LOW_YIELD)
STAGE1_REASONS = (NO_PER, NO_PBR, LOW_TURNOVER, OPERATING_LOSS, NO_OPERATING_INCOME, NO_INCOME, *USER_REASONS, NOT_CHEAP)


def active_user_reasons(cfg: ScreenConfig) -> tuple[str, ...]:
    """有設定的使用者篩選條件對應的排除原因，依檢查順序；未設定的不列入漏斗。"""
    on = {
        INDUSTRY_FILTERED: cfg.industry_only is not None or cfg.industry_exclude is not None,
        NO_PRICE: cfg.has_price,
        PRICE_OUT_OF_RANGE: cfg.has_price,
        PER_ABOVE_MAX: cfg.per_max is not None,
        LOW_YIELD: cfg.yield_min is not None,
    }
    return tuple(r for r in USER_REASONS if on[r])
LOW_ROE = f"ROE 未達 {PARAMS['min_roe']:g}%"
OPERATING_LOSS_TTM = "近 4 季本業虧損"
NET_LOSS_TTM = "近 4 季稅後虧損"
SHORT_HISTORY = f"估值歷史不足 {PARAMS['min_valuation_years']} 年"
LOW_CASH_QUALITY = "現金流品質不足"


# ---- 範圍 ----


@dataclass
class Universe:
    companies: list[ListedCompany]
    excluded: dict[str, int]  # 產業別代碼 → 排除家數


def universe(listing: dict[str, ListedCompany]) -> Universe:
    """上市公司清單中，排除金融保險業與存託憑證。"""
    excluded = {code: 0 for code in EXCLUDED_INDUSTRIES}
    kept = []
    for c in sorted(listing.values(), key=lambda c: c.code):
        if c.industry_code in EXCLUDED_INDUSTRIES:
            excluded[c.industry_code] += 1
        else:
            kept.append(c)
    return Universe(kept, excluded)


# ---- 第一段 ----


@dataclass
class Median:
    per: float | None
    pbr: float | None
    per_size: int  # 產業別本益比母體家數
    pbr_size: int
    per_fallback: bool = False  # 母體不足，本益比改用全市場中位數
    pbr_fallback: bool = False


@dataclass
class Stage1Row:
    code: str
    name: str
    industry_code: str
    industry: str
    per: float | None
    pbr: float | None
    turnover_median: float  # 元
    operating_income: float | None
    income_period: tuple[int, int] | None  # (西元年, 季別)
    close: float | None = None  # 元，依「篩選基準日的收盤價」
    close_date: date | None = None
    dividend_yield: float | None = None  # %，BWIBBU_ALL；空白為 None
    excluded: str | None = None
    per_median: float | None = None
    pbr_median: float | None = None
    rel_val: float | None = None
    rel_val_avg: float | None = None

    @property
    def passed(self) -> bool:
        return self.excluded is None


@dataclass
class Stage1:
    rows: list[Stage1Row]
    medians: dict[str, Median]  # 產業別代碼 → 實際使用的中位數
    market: Median
    days: int  # 成交金額中位數的交易日數
    config: ScreenConfig = field(default_factory=ScreenConfig)

    def count(self, reason: str) -> int:
        return sum(r.excluded == reason for r in self.rows)

    @property
    def passed(self) -> list[Stage1Row]:
        return [r for r in self.rows if r.passed]

    @property
    def fallback_industries(self) -> list[tuple[str, str, int]]:
        """改用全市場中位數的產業別與指標：(產業別名稱, 指標, 母體家數)。"""
        names = {r.industry_code: r.industry for r in self.rows}
        out = []
        for k, m in sorted(self.medians.items()):
            if m.per_fallback:
                out.append((names[k], "本益比", m.per_size))
            if m.pbr_fallback:
                out.append((names[k], "股價淨值比", m.pbr_size))
        return out


def _median(values: list[float]) -> float | None:
    return float(median(values)) if values else None


def _positive(v: Any) -> float | None:
    f = to_float(v)
    return f if f is not None and f > 0 else None


def stage1(
    uni: Universe, valuation: pd.DataFrame, income: pd.DataFrame, turnover: dict[date, dict[str, int]],
    config: ScreenConfig | None = None, closes: dict[str, tuple[float, date]] | None = None,
) -> Stage1:
    """依序檢查排除條件，計算產業中位數、估值條件與相對估值。

    valuation 欄位 code、per、pbr，另可有 dividend_yield；income 欄位 code、year、quarter、operating_income；
    turnover 為 {日期: {代號: 成交金額(元)}}，查無的日期以 0 計；closes 為 {代號: (收盤價, 日期)}。
    config 的使用者篩選條件在既有 6 個排除原因之後檢查，不影響中位數母體。
    """
    cfg = config or ScreenConfig()
    closes = closes or {}
    has_yield = "dividend_yield" in valuation.columns
    val = {r.code: (r.per, r.pbr, r.dividend_yield if has_yield else None) for r in valuation.itertuples()}
    inc = {r.code: (r.operating_income, (int(r.year), int(r.quarter))) for r in income.itertuples()}
    days = len(turnover)
    rows = []
    for c in uni.companies:
        per, pbr, dy = val.get(c.code, (None, None, None))
        op, period = inc.get(c.code, (None, None))
        values = [day.get(c.code, 0) for day in turnover.values()]
        close, close_date = closes.get(c.code, (None, None))
        row = Stage1Row(
            c.code, c.name, c.industry_code, c.industry, _positive(per), _positive(pbr),
            float(median(values)) if values else 0.0, to_float(op), period, close, close_date, to_float(dy),
        )
        if row.per is None:
            row.excluded = NO_PER
        elif row.pbr is None:
            row.excluded = NO_PBR
        elif row.turnover_median < PARAMS["min_turnover"]:
            row.excluded = LOW_TURNOVER
        elif c.code not in inc:
            row.excluded = NO_INCOME
        elif row.operating_income is None:
            row.excluded = NO_OPERATING_INCOME
        elif row.operating_income <= 0:
            row.excluded = OPERATING_LOSS
        else:
            row.excluded = user_filter(row, cfg)
        rows.append(row)

    # 中位數母體：兩個指標各自取大於 0 的公司；成交金額不足、本業虧損等排除原因不影響
    pers = [r.per for r in rows if r.per is not None]
    pbrs = [r.pbr for r in rows if r.pbr is not None]
    market = Median(_median(pers), _median(pbrs), len(pers), len(pbrs))
    medians = {}
    for ind in sorted({r.industry_code for r in rows}):
        group_per = [r.per for r in rows if r.industry_code == ind and r.per is not None]
        group_pbr = [r.pbr for r in rows if r.industry_code == ind and r.pbr is not None]
        per_fb = len(group_per) < PARAMS["min_industry_size"]
        pbr_fb = len(group_pbr) < PARAMS["min_industry_size"]
        medians[ind] = Median(
            market.per if per_fb else _median(group_per), market.pbr if pbr_fb else _median(group_pbr),
            len(group_per), len(group_pbr), per_fb, pbr_fb,
        )

    for r in rows:
        m = medians[r.industry_code]
        r.per_median, r.pbr_median = m.per, m.pbr
        if r.excluded:
            continue
        if m.per is None or m.pbr is None or not (r.per < m.per and r.pbr < m.pbr):
            r.excluded = NOT_CHEAP
            continue
        per_ratio, pbr_ratio = r.per / m.per, r.pbr / m.pbr
        r.rel_val = round(max(per_ratio, pbr_ratio), 4)  # 兩個面向都要低於中位數，一個極低不能彌補另一個
        r.rel_val_avg = round((per_ratio + pbr_ratio) / 2, 4)
    return Stage1(rows, medians, market, days, cfg)


def user_filter(row: Stage1Row, cfg: ScreenConfig) -> str | None:
    """使用者篩選條件的第一個排除原因；只檢查有設定的項目，比較時用原始數值，上下限本身符合條件。"""
    if cfg.industry_only is not None and row.industry not in cfg.industry_only:
        return INDUSTRY_FILTERED
    if cfg.industry_exclude is not None and row.industry in cfg.industry_exclude:
        return INDUSTRY_FILTERED
    if cfg.has_price:
        if row.close is None:
            return NO_PRICE
        if (cfg.price_min is not None and row.close < cfg.price_min) or (cfg.price_max is not None and row.close > cfg.price_max):
            return PRICE_OUT_OF_RANGE
    if cfg.per_max is not None and row.per > cfg.per_max:
        return PER_ABOVE_MAX
    if cfg.yield_min is not None and (row.dividend_yield is None or row.dividend_yield <= 0 or row.dividend_yield < cfg.yield_min):
        return LOW_YIELD
    return None


def ordered(s1: Stage1) -> list[Stage1Row]:
    """通過初篩的公司，依 (相對估值, 比值平均, 代號) 由小到大排序，為第二段的檢查順序。"""
    return sorted(s1.passed, key=lambda r: (r.rel_val, r.rel_val_avg, r.code))


# ---- 第二段 ----


@dataclass
class Metrics:
    per_pct_10y: float | None = None
    pbr_pct_10y: float | None = None
    per_date: date | None = None
    per_start: date | None = None  # 近 10 年區間內本益比大於 0 的第一個交易日
    pbr_start: date | None = None
    per_valid_days: int = 0  # 近 10 年區間內本益比大於 0 的交易日數
    pbr_valid_days: int = 0
    roe: float | None = None
    roe_3y_avg: float | None = None  # 近 3 個完整年度中已有年度的 ROE 平均
    roe_years_used: int = 0  # 近 3 個完整年度中 ROE 不為缺值的年數
    roe_quality: float | None = None
    roe_years_note: str | None = None  # 近 3 個完整年度不齊全時的說明；卡片與 facts.json 一律標註，不論品質分數是否被壓低
    roe_change: float | None = None
    roe_gap: float | None = None  # 近 4 季 ROE − 近 3 個完整年度 ROE 平均
    ocf: float | None = None  # 近 4 季合計（元）
    ocf_to_profit: float | None = None
    gross_margin: float | None = None
    operating_margin: float | None = None
    opex_ratio: float | None = None
    gm_change: float | None = None
    opex_change: float | None = None
    revenue_3m_yoy: float | None = None
    operating_income: float | None = None  # 近 4 季合計（元）
    net_income: float | None = None
    fcf: float | None = None
    debt_ratio: float | None = None
    ni_to_oi: float | None = None
    quarter_end: date | None = None
    revenue_month: tuple[int, int] | None = None
    missing: dict[str, str] = field(default_factory=dict)  # 指標名稱 → 缺值原因


# 計分與排除條件用的指標；任一缺值即未評分。風險標記用的數值不在此列，缺值只讓標記為「無法判斷」。
# 營業現金流 ÷ 獲利不在此列：分母 ≤ 0 時由本業虧損、稅後虧損排除，其餘缺值由三個組成項目涵蓋
METRIC_LABELS = {
    "per_pct_10y": "本益比近 10 年百分位",
    "pbr_pct_10y": "股價淨值比近 10 年百分位",
    "roe": "近 4 季 ROE",
    "operating_income": "近 4 季營業利益",
    "net_income": "近 4 季稅後淨利",
    "ocf": "近 4 季營業現金流",
    "gross_margin": "近 4 季毛利率",
    "operating_margin": "近 4 季營業利益率",
    "opex_ratio": "近 4 季營業費用率",
    "gm_change": "毛利率變化",
    "opex_change": "營業費用率變化",
    "revenue_3m_yoy": "近 3 個月營收年增率",
}


def _change(cur: float | None, prev: float | None) -> float | None:
    return None if cur is None or prev is None else round(cur - prev, 2)


def opex_ratio(q: pd.DataFrame, dates: list[date]) -> float | None:
    """營業費用率(%) = (營業毛利 − 營業利益) ÷ 營業收入 × 100；營業收入 ≤ 0 時為缺值。"""
    gp = financial_statements.quarters_total(q, "GrossProfit", dates)
    oi = financial_statements.quarters_total(q, "OperatingIncome", dates)
    return None if gp is None or oi is None else financial_statements.pct(gp - oi, financial_statements.quarters_total(q, "Revenue", dates))


def revenue_3m_yoy(table: pd.DataFrame) -> tuple[float | None, tuple[int, int] | None]:
    """近 3 個月營收年增率與最新營收月份；任一月份缺漏或去年合計 ≤ 0 時為缺值。table 為 revenue_table() 的結果。"""
    if table.empty:
        return None, None
    by_month = {(int(r.year), int(r.month)): r.revenue for r in table.itertuples()}
    y, m = int(table.iloc[0]["year"]), int(table.iloc[0]["month"])
    months = [shift_month(y, m, -i) for i in range(3)]
    cur = [by_month.get(k) for k in months]
    prev = [by_month.get((k[0] - 1, k[1])) for k in months]
    if None in cur or None in prev:
        return None, (y, m)
    return fundamentals.growth_pct(sum(cur), sum(prev)), (y, m)


def full_years(end: date) -> list[int]:
    """近 3 個完整年度：最新季度為第四季時含該年度，否則為前 3 個年度。"""
    last = end.year if end.month == 12 else end.year - 1
    return [last, last - 1, last - 2]


def stage2_metrics(
    per: pd.DataFrame, income: pd.DataFrame, balance: pd.DataFrame, cash_flow: pd.DataFrame, revenue: pd.DataFrame,
    base_date: date,
) -> Metrics:
    """第二段的指標；缺值時在 missing 記錄原因。篩選範圍已排除金融保險業，一律以一般產業計算。"""
    m = Metrics()
    per_stat, pbr_stat = valuation_10y(per, base_date)
    m.per_pct_10y, m.pbr_pct_10y = per_stat.percentile, pbr_stat.percentile
    m.per_date = per_stat.latest_date
    m.per_start, m.per_valid_days = per_stat.valid_start, per_stat.days
    m.pbr_start, m.pbr_valid_days = pbr_stat.valid_start, pbr_stat.days

    q = financial_statements.quarterly(income, balance, cash_flow)
    t = financial_statements.ttm(q)
    if t is not None:
        m.quarter_end = t.end_date
        p = t.profitability
        m.roe, m.gross_margin, m.operating_margin = p.roe, p.gross_margin, p.operating_margin
        m.opex_ratio = opex_ratio(q, t.quarters)
        m.operating_income = financial_statements.quarters_total(q, "OperatingIncome", t.quarters)
        m.net_income = financial_statements.quarters_total(q, "NetIncome", t.quarters)
        m.ocf = to_float(t.ocf)
        m.ocf_to_profit = ocf_to_profit(m.ocf, m.operating_income, m.net_income)
        if m.ocf is None:
            m.missing["ocf"] = "現金流量表不足 4 季"
        m.fcf = to_float(t.fcf)
        m.debt_ratio = financial_statements.structure(q, t.end_date).debt_ratio
        if m.operating_income is not None and m.operating_income > 0 and m.net_income is not None:
            m.ni_to_oi = round(m.net_income / m.operating_income, 2)
        # 前一年同期的近 4 季：截到最新季度往前 4 季，再以同一個 ttm() 計算
        prior_end = financial_statements.prev_quarter_end(t.end_date, 4)
        prior = financial_statements.ttm(q[q.index <= prior_end])
        if prior is not None and prior.end_date == prior_end:
            m.gm_change = _change(p.gross_margin, prior.profitability.gross_margin)
            m.opex_change = _change(m.opex_ratio, opex_ratio(q, prior.quarters))
            m.roe_change = _change(p.roe, prior.profitability.roe)
        for key in ("gm_change", "opex_change"):
            if getattr(m, key) is None:
                m.missing.setdefault(key, "財報不足 8 季")
        # 品質用 ROE：近 4 季與已有完整年度的平均取較低值，讓景氣循環高點不拿到品質高分；不跳過年度往前遞補
        by_year = {r.year: r.profitability.roe for r in financial_statements.annual(q).rows}
        years = [v for v in (by_year.get(y) for y in full_years(t.end_date)) if v is not None]
        m.roe_years_used = len(years)
        if years:
            m.roe_3y_avg = round(sum(years) / len(years), 2)
        if len(years) < 3:
            m.roe_years_note = f"近 3 個完整年度只有 {len(years)} 年，品質分數上限 {PARAMS['partial_quality_cap']:g}"
        if m.roe is not None:
            if m.roe_3y_avg is None:
                m.roe_quality = m.roe
            else:
                m.roe_quality = min(m.roe, m.roe_3y_avg)
                m.roe_gap = round(m.roe - m.roe_3y_avg, 2)

    m.revenue_3m_yoy, m.revenue_month = revenue_3m_yoy(fundamentals.revenue_table(revenue))
    for key in METRIC_LABELS:
        if getattr(m, key) is None:
            m.missing.setdefault(key, "資料不足")
    return m


def valuation_10y(per: pd.DataFrame, base_date: date) -> tuple[fundamentals.ValuationStat, fundamentals.ValuationStat]:
    """近 10 年本益比、股價淨值比的統計；兩者都排除 ≤ 0 或缺值的交易日，百分位、有效交易日數與起始日用同一個規則。

    個股報告的股價淨值比不排除 0（fundamentals.valuation），篩選另外計算，個股報告不變。
    """
    w = fundamentals.window(per, base_date, fundamentals.VALUATION_WINDOWS["10y"])
    return (fundamentals.valuation_stat(w, "PER", exclude_zero=True), fundamentals.valuation_stat(w, "PBR", exclude_zero=True))


def ocf_to_profit(ocf: float | None, operating_income: float | None, net_income: float | None) -> float | None:
    """營業現金流 ÷ max(營業利益, 稅後淨利)，四捨五入到小數第 2 位；分母 ≤ 0 或任一項缺值時為缺值。"""
    if ocf is None or operating_income is None or net_income is None:
        return None
    profit = max(operating_income, net_income)
    return round(ocf / profit, 2) if profit > 0 else None


def history_too_short(m: Metrics, base_date: date) -> str | None:
    """本益比、股價淨值比依序檢查起始日與有效交易日數，回傳第一個不符合的原因；都符合時為 None。"""
    window = years_before(base_date, PARAMS["min_valuation_years"])
    for label, start, days in (("本益比", m.per_start, m.per_valid_days), ("股價淨值比", m.pbr_start, m.pbr_valid_days)):
        if start is not None and fundamentals.start_is_late(start, window):
            return f"{label}資料起始日 {start}"
        if days < PARAMS["min_valuation_days"]:
            return f"{label}有效交易日 {days} 日"
    return None


def trend_cap(trend: float) -> float | None:
    """價值陷阱上限：趨勢分數 < trend_floor 時為 cap_at_zero + cap_span() × (趨勢 ÷ trend_floor)³，否則為 None。"""
    floor = PARAMS["trend_floor"]
    return round(PARAMS["cap_at_zero"] + cap_span() * (trend / floor) ** 3, 2) if trend < floor else None


# ---- 分數與排序 ----

SCORED, EXCLUDED, UNSCORED = "評分", "排除", "未評分"


@dataclass
class Scored:
    status: str
    reason: str | None = None
    score: float | None = None
    score_val: float | None = None
    score_quality: float | None = None
    score_trend: float | None = None
    score_raw: float | None = None  # 價值陷阱上限前的總分
    cap: float | None = None  # 價值陷阱的總分上限；趨勢分數 ≥ trend_floor 時為 None
    capped: bool = False  # 上限低於上限前的總分，總分被壓低
    quality_capped: bool = False  # 近 3 個完整年度不齊全，品質分數被壓到上限


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _range_score(x: float, span: float) -> float:
    """−span～+span 線性對應 0～100 分。"""
    return round(clamp((x + span) / (2 * span)) * 100, 2)


def score(m: Metrics, base_date: date) -> Scored:
    """依序判斷：指標缺值 → 估值歷史不足 → 近 4 季本業虧損 → 近 4 季稅後虧損 → ROE 未達門檻 → 現金流品質不足 → 評分。"""
    missing = [k for k in METRIC_LABELS if getattr(m, k) is None]
    if missing:
        k = missing[0]
        label = METRIC_LABELS[k]
        sep = " " if label[-1].isascii() else ""  # 英文縮寫與中文之間留空格，例如「近 4 季 ROE 缺值」
        return Scored(UNSCORED, f"{label}{sep}缺值（{m.missing.get(k, '資料不足')}）")
    short = history_too_short(m, base_date)
    if short:
        return Scored(UNSCORED, f"{SHORT_HISTORY}（{short}）")
    if m.operating_income <= 0:
        return Scored(EXCLUDED, OPERATING_LOSS_TTM)
    if m.net_income <= 0:
        return Scored(EXCLUDED, NET_LOSS_TTM)
    if m.roe < PARAMS["min_roe"]:
        return Scored(EXCLUDED, LOW_ROE)
    # 營業現金流、營業利益、稅後淨利都有值且獲利 > 0，比率必定可算
    if m.ocf_to_profit < PARAMS["min_ocf_to_profit"]:
        return Scored(EXCLUDED, LOW_CASH_QUALITY)
    val = round(100 - (m.per_pct_10y + m.pbr_pct_10y) / 2, 2)
    quality = round(clamp((m.roe_quality - PARAMS["min_roe"]) / (PARAMS["max_roe"] - PARAMS["min_roe"])) * 100, 2)
    quality_capped = m.roe_years_used < 3 and quality > PARAMS["partial_quality_cap"]
    if m.roe_years_used < 3:
        quality = min(quality, PARAMS["partial_quality_cap"])
    span = PARAMS["margin_change_range"]
    parts = (
        _range_score(m.gm_change, span),
        _range_score(-m.opex_change, span),  # 營業費用率下降得分較高
        _range_score(m.revenue_3m_yoy, PARAMS["revenue_yoy_range"]),
    )
    trend = round(sum(parts) / 3, 2)
    w = PARAMS["weights"]
    raw = round(val * w["估值"] + quality * w["品質"] + trend * w["趨勢"], 2)
    cap = trend_cap(trend)
    capped = cap is not None and cap < raw
    return Scored(SCORED, None, min(raw, cap) if capped else raw, val, quality, trend, raw, cap, capped, quality_capped)


# ---- 風險標記 ----

YES, NO, UNKNOWN = "是", "否", "無法判斷"


@dataclass
class Flag:
    name: str
    status: str  # 是、否、無法判斷
    value: str  # 判斷用的數值，例如「1.50 倍」
    reason: str | None = None  # 無法判斷的原因


def _flag(name: str, value: float | None, hit: bool, text: str, why: str) -> Flag:
    if value is None:
        return Flag(name, UNKNOWN, "—", why)
    return Flag(name, YES if hit else NO, text)


def risk_flags(m: Metrics) -> list[Flag]:
    """風險標記；不影響分數與排名。判斷所需的數值缺值時為「無法判斷」。"""
    fcf = m.fcf
    return [
        _flag("自由現金流為負", fcf, fcf is not None and fcf <= 0,
              f"{fcf / 1e8:,.2f} 億元" if fcf is not None else "", "自由現金流缺值（現金流量表資料不足）"),
        _flag("負債比偏高", m.debt_ratio, m.debt_ratio is not None and m.debt_ratio > PARAMS["max_debt_ratio"],
              f"{m.debt_ratio:.2f}%" if m.debt_ratio is not None else "", "負債比率缺值（資產負債表資料不足）"),
        _flag("ROE 下降", m.roe_change, m.roe_change is not None and m.roe_change <= PARAMS["roe_drop"],
              f"{m.roe_change:+.2f} 個百分點" if m.roe_change is not None else "", "ROE 變化缺值（財報不足 8 季）"),
        _flag("業外收益占比高", m.ni_to_oi, m.ni_to_oi is not None and m.ni_to_oi >= PARAMS["ni_to_oi"],
              f"{m.ni_to_oi:.2f} 倍" if m.ni_to_oi is not None else "", "稅後淨利或營業利益缺值，或營業利益 ≤ 0"),
        _flag("獲利高於長期水準", m.roe_gap, m.roe_gap is not None and m.roe_gap >= PARAMS["long_run_gap"],
              f"{m.roe_gap:+.2f} 個百分點" if m.roe_gap is not None else "", "沒有完整年度的 ROE"),
    ]


def turnover_wan(turnover: float) -> int:
    """成交金額四捨五入到萬元，報告、facts.json 與風險等級共用。"""
    return round(turnover / 1e4)


def risk_level(flags: list[Flag], turnover_median: float) -> tuple[str, str]:
    """風險等級與判定原因：高＝2 個以上標記成立；中＝1 個成立、有標記無法判斷或成交金額偏低；低＝以上皆非。不影響分數與排名。"""
    hit = [f.name for f in flags if f.status == YES]
    if len(hit) >= 2:
        return "高", f"{len(hit)} 個標記成立：" + "、".join(hit)
    reasons = [f"1 個標記成立：{hit[0]}"] if hit else []
    reasons += [f"{f.name}無法判斷" for f in flags if f.status == UNKNOWN]
    wan, limit = turnover_wan(turnover_median), turnover_wan(PARAMS["low_liquidity_turnover"])
    if wan < limit:  # 與顯示的萬元金額一致，避免「2,000 萬元，低於 2,000 萬元」
        reasons.append(f"近 {PARAMS['turnover_days']} 日成交金額中位數 {wan:,} 萬元，低於 {limit:,} 萬元")
    if reasons:
        return "中", "；".join(reasons)
    return "低", "風險標記都不成立，成交金額足夠"


def flag_names(flags: list[Flag]) -> str:
    """成立的風險標記，以「、」分隔；沒有時為「無」。"""
    return "、".join(f.name for f in flags if f.status == YES) or "無"


@dataclass
class Candidate:
    row: Stage1Row
    metrics: Metrics | None = None
    result: Scored = field(default_factory=lambda: Scored(UNSCORED, "尚未取得資料"))
    rank: int | None = None
    flags: list[Flag] = field(default_factory=list)  # 只有評分的候選股才判斷
    risk: tuple[str, str] | None = None  # (風險等級, 判定原因)

    @property
    def code(self) -> str:
        return self.row.code


def rank(candidates: list[Candidate]) -> list[Candidate]:
    """評分的候選股依總分由高到低、代號由小到大排序，並填入排名。"""
    scored = sorted((c for c in candidates if c.result.status == SCORED), key=lambda c: (-c.result.score, c.code))
    for i, c in enumerate(scored, 1):
        c.rank = i
    return scored
