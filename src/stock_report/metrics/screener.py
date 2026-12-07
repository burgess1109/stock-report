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
from stock_report.metrics import financial_statements, fundamentals
from stock_report.numbers import to_float

# 第一版的參數固定；報告的篩選說明直接列出這個字典
EXCLUDED_INDUSTRIES = {"17": "金融保險業", "91": "存託憑證"}
PARAMS: dict[str, Any] = {
    "volume_days": 20,
    "min_volume_lots": 200,
    "min_industry_size": 5,
    "shortlist": 40,
    "min_roe": 8.0,
    "max_roe": 20.0,
    "min_ocf_to_ni": 0.5,
    "margin_change_range": 5.0,  # 百分點，±5 對應 0～100 分
    "revenue_yoy_range": 20.0,  # %，±20 對應 0～100 分
    "weights": {"估值": 0.5, "品質": 0.25, "趨勢": 0.25},
    "top": 10,
}
PARAM_LABELS = [
    ("排除的產業別", "、".join(f"{v}（{k}）" for k, v in EXCLUDED_INDUSTRIES.items())),
    ("成交量門檻", f"近 {PARAMS['volume_days']} 個交易日平均成交量 ≥ {PARAMS['min_volume_lots']} 張"),
    ("產業中位數最少家數", f"{PARAMS['min_industry_size']} 家，不足時改用全市場中位數"),
    ("第二段家數上限", f"{PARAMS['shortlist']} 家"),
    ("ROE 門檻", f"近 4 季 ROE ≥ {PARAMS['min_roe']:g}%"),
    ("現金流品質門檻", f"近 4 季營業現金流 ÷ 稅後淨利 ≥ {PARAMS['min_ocf_to_ni']:g}"),
    ("品質分數範圍", f"ROE {PARAMS['min_roe']:g}% 對應 0 分、{PARAMS['max_roe']:g}% 以上對應 100 分"),
    ("毛利率、營業利益率變化範圍", f"−{PARAMS['margin_change_range']:g}～+{PARAMS['margin_change_range']:g} 個百分點對應 0～100 分"),
    ("營收年增率範圍", f"−{PARAMS['revenue_yoy_range']:g}%～+{PARAMS['revenue_yoy_range']:g}% 對應 0～100 分"),
    ("權重", "、".join(f"{k} {v:.0%}" for k, v in PARAMS["weights"].items())),
    ("前幾名", f"{PARAMS['top']} 名"),
]

NO_PER = "無本益比"
NO_PBR = "無股價淨值比"
LOW_VOLUME = "成交量不足"
OPERATING_LOSS = "本業虧損"
NO_OPERATING_INCOME = "營業利益缺值"
NO_INCOME = "查無一般業損益表"
NOT_CHEAP = "估值未低於中位數"
STAGE1_REASONS = (NO_PER, NO_PBR, LOW_VOLUME, OPERATING_LOSS, NO_OPERATING_INCOME, NO_INCOME, NOT_CHEAP)
NO_VALUATION = (NO_PER, NO_PBR)  # 這兩個原因排除的公司不納入中位數母體
LOW_ROE = "ROE 未達 8%"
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
    size: int  # 產業別母體家數
    fallback: bool  # 母體不足，改用全市場中位數


@dataclass
class Stage1Row:
    code: str
    name: str
    industry_code: str
    industry: str
    per: float | None
    pbr: float | None
    volume_avg: float
    operating_income: float | None
    income_period: tuple[int, int] | None  # (西元年, 季別)
    excluded: str | None = None
    per_median: float | None = None
    pbr_median: float | None = None
    rel_val: float | None = None

    @property
    def passed(self) -> bool:
        return self.excluded is None


@dataclass
class Stage1:
    rows: list[Stage1Row]
    medians: dict[str, Median]  # 產業別代碼 → 實際使用的中位數
    market: Median
    days: int  # 平均成交量的交易日數

    def count(self, reason: str) -> int:
        return sum(r.excluded == reason for r in self.rows)

    @property
    def passed(self) -> list[Stage1Row]:
        return [r for r in self.rows if r.passed]

    @property
    def fallback_industries(self) -> list[tuple[str, int]]:
        """改用全市場中位數的產業別：(產業別名稱, 母體家數)。"""
        names = {r.industry_code: r.industry for r in self.rows}
        return [(names[k], m.size) for k, m in sorted(self.medians.items()) if m.fallback]


def _median(values: list[float]) -> float | None:
    return float(median(values)) if values else None


def _positive(v: Any) -> float | None:
    f = to_float(v)
    return f if f is not None and f > 0 else None


def stage1(
    uni: Universe, valuation: pd.DataFrame, income: pd.DataFrame, volumes: dict[date, dict[str, int]]
) -> Stage1:
    """依序檢查排除條件，計算產業中位數、估值條件與相對估值。

    valuation 欄位 code、per、pbr；income 欄位 code、year、quarter、operating_income；volumes 為 {日期: {代號: 股數}}。
    """
    val = {r.code: (r.per, r.pbr) for r in valuation.itertuples()}
    inc = {r.code: (r.operating_income, (int(r.year), int(r.quarter))) for r in income.itertuples()}
    days = len(volumes)
    rows = []
    for c in uni.companies:
        per, pbr = val.get(c.code, (None, None))
        op, period = inc.get(c.code, (None, None))
        shares = sum(day.get(c.code, 0) for day in volumes.values())
        row = Stage1Row(
            c.code, c.name, c.industry_code, c.industry, _positive(per), _positive(pbr),
            shares / 1000 / days if days else 0.0, to_float(op), period,
        )
        if row.per is None:
            row.excluded = NO_PER
        elif row.pbr is None:
            row.excluded = NO_PBR
        elif row.volume_avg < PARAMS["min_volume_lots"]:
            row.excluded = LOW_VOLUME
        elif c.code not in inc:
            row.excluded = NO_INCOME
        elif row.operating_income is None:
            row.excluded = NO_OPERATING_INCOME
        elif row.operating_income <= 0:
            row.excluded = OPERATING_LOSS
        rows.append(row)

    # 中位數母體：不因「無本益比」「無股價淨值比」排除的公司；成交量不足、本業虧損等仍納入
    population = [r for r in rows if r.excluded not in NO_VALUATION]
    market = Median(_median([r.per for r in population]), _median([r.pbr for r in population]), len(population), False)
    medians = {}
    for ind in sorted({r.industry_code for r in rows}):
        group = [r for r in population if r.industry_code == ind]
        if len(group) < PARAMS["min_industry_size"]:
            medians[ind] = Median(market.per, market.pbr, len(group), True)
        else:
            medians[ind] = Median(_median([r.per for r in group]), _median([r.pbr for r in group]), len(group), False)

    for r in rows:
        m = medians[r.industry_code]
        r.per_median, r.pbr_median = m.per, m.pbr
        if r.excluded:
            continue
        if m.per is None or m.pbr is None or not (r.per < m.per and r.pbr < m.pbr):
            r.excluded = NOT_CHEAP
            continue
        r.rel_val = round((r.per / m.per + r.pbr / m.pbr) / 2, 4)
    return Stage1(rows, medians, market, days)


def shortlist(s1: Stage1, limit: int | None = None) -> tuple[list[Stage1Row], int]:
    """依相對估值由小到大、代號由小到大取前 limit 家（預設 PARAMS["shortlist"]）；回傳 (候選股, 超過上限的家數)。"""
    limit = PARAMS["shortlist"] if limit is None else limit
    passed = sorted(s1.passed, key=lambda r: (r.rel_val, r.code))
    return passed[:limit], max(len(passed) - limit, 0)


# ---- 第二段 ----


@dataclass
class Metrics:
    per_pct_10y: float | None = None
    pbr_pct_10y: float | None = None
    per_date: date | None = None
    roe: float | None = None
    ocf_to_ni: float | None = None
    gross_margin: float | None = None
    operating_margin: float | None = None
    gm_change: float | None = None
    om_change: float | None = None
    revenue_ytd_yoy: float | None = None
    quarter_end: date | None = None
    revenue_month: tuple[int, int] | None = None
    missing: dict[str, str] = field(default_factory=dict)  # 指標名稱 → 缺值原因


METRIC_LABELS = {
    "per_pct_10y": "本益比近 10 年百分位",
    "pbr_pct_10y": "股價淨值比近 10 年百分位",
    "roe": "近 4 季 ROE",
    "ocf_to_ni": "近 4 季營業現金流 ÷ 稅後淨利",
    "gross_margin": "近 4 季毛利率",
    "operating_margin": "近 4 季營業利益率",
    "gm_change": "毛利率變化",
    "om_change": "營業利益率變化",
    "revenue_ytd_yoy": "今年累計營收年增率",
}


def _change(cur: float | None, prev: float | None) -> float | None:
    return None if cur is None or prev is None else round(cur - prev, 2)


def stage2_metrics(
    per: pd.DataFrame, income: pd.DataFrame, balance: pd.DataFrame, cash_flow: pd.DataFrame, revenue: pd.DataFrame,
    base_date: date,
) -> Metrics:
    """第二段的指標；缺值時在 missing 記錄原因。篩選範圍已排除金融保險業，一律以一般產業計算。"""
    m = Metrics()
    stats = fundamentals.valuation(per, base_date)
    m.per_pct_10y = stats["PER"]["10y"].percentile
    m.pbr_pct_10y = stats["PBR"]["10y"].percentile
    m.per_date = stats["PER"]["10y"].latest_date

    q = financial_statements.quarterly(income, balance, cash_flow)
    t = financial_statements.ttm(q)
    if t is not None:
        m.quarter_end = t.end_date
        p = t.profitability
        m.roe, m.gross_margin, m.operating_margin = p.roe, p.gross_margin, p.operating_margin
        m.ocf_to_ni = t.ocf_to_net_income
        if t.ocf_to_net_income_note:
            m.missing["ocf_to_ni"] = t.ocf_to_net_income_note
        # 前一年同期的近 4 季：截到最新季度往前 4 季，再以同一個 ttm() 計算
        prior_end = financial_statements.prev_quarter_end(t.end_date, 4)
        prior = financial_statements.ttm(q[q.index <= prior_end])
        if prior is not None and prior.end_date == prior_end:
            m.gm_change = _change(p.gross_margin, prior.profitability.gross_margin)
            m.om_change = _change(p.operating_margin, prior.profitability.operating_margin)
        for key in ("gm_change", "om_change"):
            if getattr(m, key) is None:
                m.missing.setdefault(key, "財報不足 8 季")

    table = fundamentals.revenue_table(revenue)
    cum = fundamentals.cumulative_revenue(table)
    if cum is not None:
        m.revenue_ytd_yoy = cum.ytd_yoy
        m.revenue_month = (cum.latest_year, cum.latest_month)
    for key, label in METRIC_LABELS.items():
        if getattr(m, key) is None:
            m.missing.setdefault(key, "資料不足")
    return m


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


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _range_score(x: float, span: float) -> float:
    """−span～+span 線性對應 0～100 分。"""
    return round(clamp((x + span) / (2 * span)) * 100, 2)


def score(m: Metrics) -> Scored:
    """依序判斷：未評分（任一指標缺值）→ ROE 未達門檻 → 現金流品質不足 → 評分。"""
    missing = [k for k in METRIC_LABELS if getattr(m, k) is None]
    if missing:
        k = missing[0]
        label = METRIC_LABELS[k]
        sep = " " if label[-1].isascii() else ""  # 英文縮寫與中文之間留空格，例如「近 4 季 ROE 缺值」
        return Scored(UNSCORED, f"{label}{sep}缺值（{m.missing.get(k, '資料不足')}）")
    if m.roe < PARAMS["min_roe"]:
        return Scored(EXCLUDED, LOW_ROE)
    if m.ocf_to_ni < PARAMS["min_ocf_to_ni"]:
        return Scored(EXCLUDED, LOW_CASH_QUALITY)
    val = round(100 - (m.per_pct_10y + m.pbr_pct_10y) / 2, 2)
    quality = round(clamp((m.roe - PARAMS["min_roe"]) / (PARAMS["max_roe"] - PARAMS["min_roe"])) * 100, 2)
    span = PARAMS["margin_change_range"]
    parts = (
        _range_score(m.gm_change, span),
        _range_score(m.om_change, span),
        _range_score(m.revenue_ytd_yoy, PARAMS["revenue_yoy_range"]),
    )
    trend = round(sum(parts) / 3, 2)
    w = PARAMS["weights"]
    total = round(val * w["估值"] + quality * w["品質"] + trend * w["趨勢"], 2)
    return Scored(SCORED, None, total, val, quality, trend)


@dataclass
class Candidate:
    row: Stage1Row
    metrics: Metrics | None = None
    result: Scored = field(default_factory=lambda: Scored(UNSCORED, "尚未取得資料"))
    rank: int | None = None

    @property
    def code(self) -> str:
        return self.row.code


def rank(candidates: list[Candidate]) -> list[Candidate]:
    """評分的候選股依總分由高到低、代號由小到大排序，並填入排名。"""
    scored = sorted((c for c in candidates if c.result.status == SCORED), key=lambda c: (-c.result.score, c.code))
    for i, c in enumerate(scored, 1):
        c.rank = i
    return scored
