"""把篩選結果整理成篩選報告的 view model。規則見 openspec/specs/screen-report/spec.md。

與個股報告的 builder.py 分開，避免影響既有報告的 context；樣式與格式化函式共用。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from stock_report.data.models import DatasetResult, DatasetStatus, success_text
from stock_report.data.twse import LISTING_SOURCE, DailyVolumes
from stock_report.metrics import screener as sc
from stock_report.report.builder import _env

TITLE = "估值偏低候選排序"
DISCLAIMER = "本報告依固定公式整理公開資料並排序，排序不代表公司價值或未來報酬，不構成投資建議。"
SCORE_NOTE = "分數只反映本篩選的公式，不代表公司價值或未來報酬。"
EXCLUSION_REASONS = {
    "17": "金融保險業的損益表沒有營業毛利，資產負債結構也與一般產業不同，本益比、股價淨值比、毛利率與營業利益率"
          "不適合與其他產業放在一起比較；本篩選的條件不適用於金融保險業，因此不列入。",
    "91": "存託憑證的財報為外國公司依當地規定編製，不在證交所一般業財報資料中。",
}
SOURCE_NOTE = (
    "第一段的本益比、股價淨值比來自證交所 BWIBBU_ALL；第二段的近 10 年百分位來自 FinMind TaiwanStockPER。"
    "兩者來源不同，最新值可能略有差異。"
)
FORMULAS = [
    ("篩選範圍", "證交所上市公司清單，排除金融保險業（產業別 17）與存託憑證（產業別 91）"),
    ("篩選基準日", "每日收盤行情已發布的最新交易日：先取加權指數的最新交易日，該日每日收盤行情尚未發布時改用前一個交易日，只退回一次"),
    ("初篩排除條件", "依序檢查，第一個不符合的條件即為排除原因：無本益比（空白或 ≤ 0）→ 無股價淨值比（空白或 ≤ 0）→ "
     "近 20 日平均成交量 < 200 張 → 今年累計營業利益 ≤ 0 → 營業利益空白或無法解析 → 一般業綜合損益表中查無該公司"),
    ("近 20 日平均成交量", "近 20 日平均成交量(張) = 篩選基準日起往前 20 個交易日（含篩選基準日）的成交股數合計 ÷ 1000 ÷ 20；"
     "某日查無該公司或成交股數為 0 時以 0 計；交易日以加權指數為準"),
    ("產業中位數", "母體為篩選範圍內、同產業別、不因「無本益比」「無股價淨值比」排除的公司；母體少於 5 家時改用全市場中位數；"
     "家數為偶數時取中間兩個值的平均"),
    ("估值條件", "本益比 < 本益比中位數，且股價淨值比 < 股價淨值比中位數"),
    ("相對估值", "相對估值 = (本益比 ÷ 本益比中位數 + 股價淨值比 ÷ 股價淨值比中位數) ÷ 2，四捨五入到小數第 4 位"),
    ("第二段候選", "通過初篩的公司依相對估值由小到大、代號由小到大取前 40 家"),
    ("近 10 年百分位", "百分位(%) = 篩選基準日往前 10 年內，本益比（或股價淨值比）小於或等於最新值的交易日數 ÷ 有效交易日數 × 100；"
     "本益比為 0 或缺值的交易日排除；數值為 FinMind TaiwanStockPER 的來源數字，不重算"),
    ("近 4 季比率", "與個股報告相同：毛利率 = 營業毛利 ÷ 營業收入 × 100；營業利益率 = 營業利益 ÷ 營業收入 × 100；"
     "ROE = 近 4 季歸屬母公司淨利 ÷ 平均歸屬母公司權益 × 100；營業現金流 ÷ 稅後淨利以近 4 季合計計算"),
    ("營業費用率", "營業費用率 = (營業毛利 − 營業利益) ÷ 營業收入 × 100，以近 4 季合計計算"),
    ("毛利率、營業費用率變化", "近 4 季比率 − 前一年同期的近 4 季比率（百分點）；前一年同期為以最新季度往前 4 季的季度為最新季度的近 4 季"),
    ("近 3 個月營收年增率", "(最新 3 個月營收合計 − 去年同期 3 個月合計) ÷ 去年同期 3 個月合計 × 100；任一月份缺漏時為缺值"),
    ("品質用 ROE", "min(近 4 季 ROE, 近 3 個完整年度 ROE 平均)；近 3 個完整年度為最新季度所在年度之前的 3 個年度"
     "（最新季度為第四季時含當年度），年度 ROE 與個股報告相同；任一年度缺值時只用近 4 季"),
    ("估值歷史下限", "本益比資料在近 10 年區間的實際起始日，晚於篩選基準日往前 3 年超過 14 個日曆日時，不評分"),
    ("第二段排除條件", "依序判斷：任一指標缺值為未評分 → 估值歷史不足 3 年為未評分 → 近 4 季營業利益 ≤ 0 → "
     "近 4 季 ROE < 8% → 近 4 季營業現金流 ÷ 稅後淨利 < 0.5"),
    ("分數", "clamp(x, 0, 1) 表示 x < 0 取 0、x > 1 取 1。估值分數 = 100 − (本益比近 10 年百分位 + 股價淨值比近 10 年百分位) ÷ 2；"
     "品質分數 = clamp((品質用 ROE − 8) ÷ (20 − 8), 0, 1) × 100；毛利率變化分數 = clamp((毛利率變化 + 5) ÷ 10, 0, 1) × 100；"
     "營業費用率變化分數 = clamp((5 − 營業費用率變化) ÷ 10, 0, 1) × 100；營收分數 = clamp((近 3 個月營收年增率 + 20) ÷ 40, 0, 1) × 100；"
     "趨勢分數 = 三者平均；總分 = 估值分數 × 0.5 + 品質分數 × 0.25 + 趨勢分數 × 0.25。各分數四捨五入到小數第 2 位，總分以四捨五入後的分數計算"),
    ("價值陷阱上限", "趨勢分數 < 30 時，總分 = min(依公式計算的總分, 50)，並列出上限前的總分"),
    ("風險標記", "不影響分數與排名。自由現金流為負：近 4 季自由現金流 ≤ 0；負債比偏高：最新一季負債比率 > 60%；"
     "ROE 下降：近 4 季 ROE − 前一年同期近 4 季 ROE ≤ −5 個百分點；業外收益占比高：近 4 季稅後淨利 ÷ 營業利益 ≥ 1.2"
     "（以稅率 20% 估算，約三分之一的稅前淨利來自營業外收入）；獲利高於長期水準：近 4 季 ROE − 近 3 個完整年度 ROE 平均 ≥ 15 個百分點；"
     "判斷所需數值缺值時為「無法判斷」"),
    ("風險等級", "依序判斷，不影響分數與排名：任一風險標記成立為「高」；沒有標記成立，但有標記無法判斷或近 20 日平均成交量 < 500 張為「中」；"
     "其餘為「低」"),
    ("排序", "依總分由高到低，同分依代號由小到大；前 10 名列入排序，其餘列為其他評分候選"),
]
RISK_CLASS = {"低": "low", "中": "mid", "高": "high"}
FINMIND_LABELS = ("本益比", "損益表", "資產負債表", "現金流量表", "月營收")


@dataclass
class ScreenInput:
    now: datetime
    base_date: date
    listing_count: int
    listing_as_of: date | None
    listing_status: str
    taiex: DatasetResult
    valuation: DatasetResult
    income: DatasetResult
    volumes: DailyVolumes
    universe: sc.Universe
    stage1: sc.Stage1
    shortlist: list[sc.Stage1Row]
    over_limit: int
    candidates: list[sc.Candidate]
    finmind: dict[str, dict[str, DatasetResult]] = field(default_factory=dict)  # 代號 → 資料集 → 結果
    base_note: str | None = None  # 篩選基準日退回前一個交易日的說明


def funnel(inp: ScreenInput) -> list[tuple[str, str, int]]:
    """(代號, 說明, 家數)；代號供 facts.json 的 funnel.<step> 使用。"""
    s1, cands = inp.stage1, inp.candidates
    status = Counter(c.result.status for c in cands)
    reasons = Counter(c.result.reason for c in cands if c.result.status == sc.EXCLUDED)
    return [
        ("listed", "上市公司清單", inp.listing_count),
        ("excluded_financial", "排除：金融保險業", inp.universe.excluded.get("17", 0)),
        ("excluded_dr", "排除：存託憑證", inp.universe.excluded.get("91", 0)),
        ("scope", "篩選範圍", len(inp.universe.companies)),
        ("no_per", f"初篩排除：{sc.NO_PER}", s1.count(sc.NO_PER)),
        ("no_pbr", f"初篩排除：{sc.NO_PBR}", s1.count(sc.NO_PBR)),
        ("low_volume", f"初篩排除：{sc.LOW_VOLUME}", s1.count(sc.LOW_VOLUME)),
        ("operating_loss", f"初篩排除：{sc.OPERATING_LOSS}", s1.count(sc.OPERATING_LOSS)),
        ("no_operating_income", f"初篩排除：{sc.NO_OPERATING_INCOME}", s1.count(sc.NO_OPERATING_INCOME)),
        ("no_income", f"初篩排除：{sc.NO_INCOME}", s1.count(sc.NO_INCOME)),
        ("not_cheap", f"初篩排除：{sc.NOT_CHEAP}", s1.count(sc.NOT_CHEAP)),
        ("passed", "通過初篩", len(s1.passed)),
        ("over_limit", "超過第二段家數上限", inp.over_limit),
        ("shortlist", "進入第二段", len(inp.shortlist)),
        ("excluded_oi_ttm", f"第二段排除：{sc.OPERATING_LOSS_TTM}", reasons[sc.OPERATING_LOSS_TTM]),
        ("excluded_roe", f"第二段排除：{sc.LOW_ROE}", reasons[sc.LOW_ROE]),
        ("excluded_cash", f"第二段排除：{sc.LOW_CASH_QUALITY}", reasons[sc.LOW_CASH_QUALITY]),
        ("unscored", "未評分", status[sc.UNSCORED]),
        ("scored", "評分", status[sc.SCORED]),
    ]


def candidate_row(c: sc.Candidate) -> dict:
    m, r, row = c.metrics or sc.Metrics(), c.result, c.row
    return {
        "rank": c.rank, "code": c.code, "name": row.name, "industry": row.industry,
        "score": r.score, "score_val": r.score_val, "score_quality": r.score_quality, "score_trend": r.score_trend,
        "per": row.per, "pbr": row.pbr, "per_median": row.per_median, "pbr_median": row.pbr_median, "rel_val": row.rel_val,
        "per_pct_10y": m.per_pct_10y, "pbr_pct_10y": m.pbr_pct_10y, "per_date": m.per_date,
        "roe": m.roe, "roe_3y_avg": m.roe_3y_avg, "roe_quality": m.roe_quality, "roe_years_note": m.roe_years_note,
        "roe_change": m.roe_change, "ocf_to_ni": m.ocf_to_ni,
        "gross_margin": m.gross_margin, "operating_margin": m.operating_margin, "opex_ratio": m.opex_ratio,
        "gm_change": m.gm_change, "opex_change": m.opex_change, "quarter_end": m.quarter_end,
        "revenue_3m_yoy": m.revenue_3m_yoy, "revenue_month": m.revenue_month, "volume_avg": row.volume_avg,
        "fcf": m.fcf, "debt_ratio": m.debt_ratio, "ni_to_oi": m.ni_to_oi,
        "score_raw": r.score_raw, "capped": r.capped, "flags": c.flags, "flag_names": sc.flag_names(c.flags),
        "roe_gap": m.roe_gap, "risk_level": c.risk[0] if c.risk else None, "risk_reason": c.risk[1] if c.risk else None,
        "risk_class": RISK_CLASS.get(c.risk[0]) if c.risk else None,
        "status": r.status, "reason": r.reason,
    }


def unscored_reason(results: dict[str, DatasetResult]) -> str | None:
    """第二段的資料集無法取得時的未評分原因；全部成功時為 None。"""
    for res in results.values():
        if res.ok:
            continue
        if res.status is DatasetStatus.UNAVAILABLE_QUOTA:
            return "FinMind 請求額度已用完"
        return f"{res.name}無法取得：{res.reason}"
    return None


def income_periods(inp: ScreenInput) -> list[tuple[str, int]]:
    """一般業損益表中各季別的家數，例如 [("2026 Q3", 950)]。"""
    if not inp.income.ok:
        return []
    counts = Counter((int(r.year), int(r.quarter)) for r in inp.income.frame.itertuples())
    return [(f"{y} Q{q}", n) for (y, q), n in sorted(counts.items(), reverse=True)]


def datasets(inp: ScreenInput) -> list[dict]:
    out = [{"name": "上市公司清單", "source": LISTING_SOURCE, "latest_date": inp.listing_as_of, "fetched_at": None,
            "start": None, "end": None, "status": inp.listing_status}]
    for res in (inp.taiex, inp.valuation, inp.income):
        out.append({"name": res.name, "source": res.meta.source, "latest_date": res.meta.latest_date,
                    "fetched_at": res.meta.fetched_at, "start": res.meta.start_date, "end": res.meta.end_date,
                    "status": res.status_text})
    v = inp.volumes
    out.append({"name": f"每日收盤行情（{len(v.volumes)} 個交易日）", "source": v.meta.source, "latest_date": v.meta.latest_date,
                "fetched_at": v.meta.fetched_at, "start": v.meta.start_date, "end": v.meta.end_date,
                "status": daily_status(v)})
    return out


def daily_status(v: DailyVolumes) -> str:
    text = f"{len(v.volumes)} 日" + success_text(v.meta.from_cache, v.meta.fetched_at, None)
    if v.stale_dates:
        text += "；使用過期快取的日期：" + "、".join(d.isoformat() for d in sorted(v.stale_dates))
    return text


def finmind_summary(inp: ScreenInput) -> list[tuple[str, str, str]]:
    """第二段各候選股的 FinMind 狀態：(代號, 名稱, 狀態)。"""
    out = []
    for c in inp.candidates:
        results = inp.finmind.get(c.code, {})
        reason = unscored_reason(results) if results else "未請求"
        out.append((c.code, c.row.name, "成功" if reason is None else f"無法取得：{reason}"))
    return out


def build_screen_context(inp: ScreenInput) -> dict:
    ranked = [c for c in inp.candidates if c.rank is not None]
    ranked.sort(key=lambda c: c.rank)
    top, rest = ranked[: sc.PARAMS["top"]], ranked[sc.PARAMS["top"]:]
    others = sorted((c for c in inp.candidates if c.rank is None), key=lambda c: (c.result.status, c.code))
    val_date = inp.valuation.meta.latest_date
    return {
        "title": TITLE,
        "disclaimer": DISCLAIMER,
        "score_note": SCORE_NOTE,
        "generated_at": inp.now,
        "base_date": inp.base_date,
        "base_note": inp.base_note,
        "valuation_date": val_date,
        "valuation_date_differs": val_date is not None and val_date != inp.base_date,
        "income_periods": income_periods(inp),
        "params": sc.PARAM_LABELS,
        "exclusions": [(sc.EXCLUDED_INDUSTRIES[k], inp.universe.excluded.get(k, 0), EXCLUSION_REASONS[k]) for k in sc.EXCLUDED_INDUSTRIES],
        "fallback_industries": inp.stage1.fallback_industries,
        "market_median": inp.stage1.market,
        "funnel": funnel(inp),
        "top": [candidate_row(c) for c in top],
        "rest": [candidate_row(c) for c in rest],
        "others": [candidate_row(c) for c in others],
        "source_note": SOURCE_NOTE,
        "datasets": datasets(inp),
        "finmind_datasets": FINMIND_LABELS,
        "formulas": FORMULAS,
        "volume_days": inp.stage1.days,
        "shortlist_limit": sc.PARAMS["shortlist"],
        "trend_floor": sc.PARAMS["trend_floor"],
        "capped_total": sc.PARAMS["capped_total"],
    }


def render(context: dict) -> str:
    return _env().get_template("screen.html.j2").render(**context)
