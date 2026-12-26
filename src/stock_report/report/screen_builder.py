"""把篩選結果整理成篩選報告的 view model。規則見 openspec/specs/screen-report/spec.md。

與個股報告的 builder.py 分開，避免影響既有報告的 context；樣式與格式化函式共用。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from stock_report.data.models import DatasetResult, DatasetStatus, success_text
from stock_report.data.twse import LISTING_SOURCE, DailyTurnover
from stock_report.metrics import fundamentals, screen_config
from stock_report.metrics import screener as sc
from stock_report.metrics.screen_config import ScreenConfig
from stock_report.report.builder import _env

TITLE = "估值偏低候選排序"
DISCLAIMER = "本報告依固定公式整理公開資料並排序，排序不代表公司價值或未來報酬，不構成投資建議。"
SCORE_NOTE = "分數只反映本篩選的公式，不代表公司價值或未來報酬。"
EXCLUSION_REASONS = {
    "17": "金融保險業的損益表沒有營業毛利，資產負債結構也與一般產業不同，本益比、股價淨值比、毛利率與營業利益率"
          "不適合與其他產業放在一起比較；本篩選的條件不適用於金融保險業，因此不列入。",
    "91": "存託憑證的財報為外國公司依當地規定編製，不在證交所一般業財報資料中。",
}
VERSION_NOTE = (
    "所有資料為取得當時的版本，不是篩選基準日當時可得的版本：財報與月營收包含取得時已公布的全部期別，"
    "可能晚於篩選基準日公布或已經更正；以過去的快取重新執行時，結果反映快取取得時的資料。"
)
SCOPE_NOTE = "篩選範圍只含證交所上市公司，不含上櫃、興櫃公司。"
CHEAP_NOTE = (
    "本報告的「估值偏低」指本益比與股價淨值比都低於比較用的中位數（產業別或全市場），不表示價格低於公司價值；"
    f"估值分數另反映兩者在自身近 {fundamentals.VALUATION_WINDOWS['10y']} 年區間的位置。"
)
SOURCE_NOTE = (
    "第一段的本益比、股價淨值比來自證交所 BWIBBU_ALL；第二段的近 10 年百分位來自 FinMind TaiwanStockPER。"
    "兩者來源不同，最新值可能略有差異。"
)


def not_checked_note() -> str:
    """未檢查家數的意義；附錄公式與漏斗下方的註記共用。"""
    p = sc.PARAMS
    return (f"檢查上限 {p['max_checked']} 家內尚未檢查的家數；評分達 {p['max_scored']} 家時可能提早停止，"
            "這些公司不一定都會評分")


def _wan(yuan: float) -> str:
    return f"{yuan / 1e4:,.0f} 萬元"


def formulas(cfg: ScreenConfig | None = None) -> list[tuple[str, str]]:
    """附錄的公式說明；門檻一律由 sc.PARAMS 與設定產生，參數改變時文字跟著改變。"""
    P, W = sc.PARAMS, sc.PARAMS["weights"]
    cfg = cfg or ScreenConfig()
    return [
        ("篩選範圍", "證交所上市公司清單，不含上櫃、興櫃公司；排除金融保險業（產業別 17）與存託憑證（產業別 91）"),
        ("篩選基準日", "每日收盤行情已發布的最新交易日：先取加權指數的最新交易日，該日每日收盤行情尚未發布時改用前一個交易日，只退回一次"),
        ("初篩排除條件", "依序檢查，第一個不符合的條件即為排除原因：無本益比（空白或 ≤ 0）→ 無股價淨值比（空白或 ≤ 0）→ "
         f"近 {P['turnover_days']} 日成交金額中位數 < {_wan(P['min_turnover'])} → 最新一期累計營業利益 ≤ 0 → 營業利益空白或無法解析 → 一般業綜合損益表中查無該公司；"
         "之後依序檢查設定檔有設定的使用者篩選條件：產業別 → 查無股價 → 股價範圍 → 本益比上限 → 最低殖利率"),
        ("使用者篩選條件", "只在設定檔有設定時檢查，上下限本身符合條件，比較時用原始數值；被排除的公司仍納入產業與全市場中位數的母體。"
         "股價為篩選基準日的收盤價（未還原除權息），當日無成交時用近 "
         f"{P['turnover_days']} 個交易日中最近一個收盤價；殖利率為證交所 BWIBBU_ALL 提供的殖利率（以最近一年度現金股利計算），"
         "空白或 0 視為未達門檻"),
        (f"近 {P['turnover_days']} 日成交金額中位數", f"篩選基準日起往前 {P['turnover_days']} 個交易日（含篩選基準日）每日成交金額的中位數，"
         f"即由小到大排序後第 {P['turnover_days'] // 2} 與第 {P['turnover_days'] // 2 + 1} 個值的平均；"
         f"某日查無該公司或成交金額為 0 時以 0 計，仍納入 {P['turnover_days']} 個值；交易日以加權指數為準"),
        ("產業中位數", f"本益比與股價淨值比各用自己的母體：篩選範圍內、同產業別、該指標 > 0 的公司；某個指標的母體少於 {P['min_industry_size']} 家時，"
         "該指標改用全市場中位數；家數為偶數時取中間兩個值的平均"),
        ("估值條件", "本益比 < 本益比中位數，且股價淨值比 < 股價淨值比中位數"),
        ("相對估值", "相對估值 = max(本益比 ÷ 本益比中位數, 股價淨值比 ÷ 股價淨值比中位數)；比值平均 = 兩個比值的平均；"
         "皆四捨五入到小數第 4 位"),
        ("第二段候選", f"通過初篩的公司依相對估值、比值平均、代號由小到大排序，逐家檢查，直到評分達 {P['max_scored']} 家、已檢查 {P['max_checked']} 家或 FinMind 額度用完；"
         f"額度用完時排名為暫定。代號以字串比較。未檢查家數 = min(通過初篩家數, {P['max_checked']}) − 已檢查家數，"
         f"即{not_checked_note()}"),
        ("近 10 年百分位", "百分位(%) = 篩選基準日往前 10 年內，本益比（或股價淨值比）小於或等於最新值的交易日數 ÷ 有效交易日數 × 100；"
         "本益比與股價淨值比都排除 ≤ 0 或缺值的交易日（個股報告的股價淨值比不排除 0）；數值為 FinMind TaiwanStockPER 的來源數字，不重算"),
        ("近 4 季比率", "與個股報告相同：毛利率 = 營業毛利 ÷ 營業收入 × 100；營業利益率 = 營業利益 ÷ 營業收入 × 100；"
         "ROE = 近 4 季歸屬母公司淨利 ÷ 平均歸屬母公司權益 × 100"),
        ("營業現金流 ÷ 獲利", "近 4 季營業現金流 ÷ max(近 4 季營業利益, 近 4 季稅後淨利)，四捨五入到小數第 2 位；分母 ≤ 0 時為缺值"),
        ("營業費用率", "營業費用率 = (營業毛利 − 營業利益) ÷ 營業收入 × 100，以近 4 季合計計算"),
        ("毛利率、營業費用率變化", "近 4 季比率 − 前一年同期的近 4 季比率（百分點）；前一年同期為以最新季度往前 4 季的季度為最新季度的近 4 季"),
        ("近 3 個月營收年增率", "(最新 3 個月營收合計 − 去年同期 3 個月合計) ÷ 去年同期 3 個月合計 × 100；任一月份缺漏時為缺值"),
        ("品質用 ROE", "近 3 個完整年度為最新季度所在年度之前的 3 個年度（最新季度為第四季時含當年度），年度 ROE 與個股報告相同，"
         "4 季不齊全的年度視為缺值、不往前遞補；n 為 ROE 不為缺值的年數。n ≥ 1 時品質用 ROE = min(近 4 季 ROE, n 個年度 ROE 平均)；"
         f"n = 0 時只用近 4 季；n < 3 時品質分數上限 {P['partial_quality_cap']:g}"),
        ("估值歷史下限", "本益比與股價淨值比分別檢查，任一項不符合即不評分：近 10 年區間內該指標第一個 > 0 的交易日，晚於篩選基準日往前 "
         f"{P['min_valuation_years']} 年超過 {fundamentals.START_TOLERANCE_DAYS} 個日曆日，"
         f"或近 10 年區間內該指標 > 0 的交易日少於 {P['min_valuation_days']} 日"),
        ("第二段排除條件", f"依序判斷：任一指標缺值為未評分 → 估值歷史不足 {P['min_valuation_years']} 年為未評分 → 近 4 季營業利益 ≤ 0 → "
         f"近 4 季稅後淨利 ≤ 0 → 近 4 季 ROE < {P['min_roe']:g}% → 近 4 季營業現金流 ÷ 獲利 < {P['min_ocf_to_profit']:g}"),
        ("分數", "clamp(x, 0, 1) 表示 x < 0 取 0、x > 1 取 1。估值分數 = 100 − (本益比近 10 年百分位 + 股價淨值比近 10 年百分位) ÷ 2；"
         f"品質分數 = clamp((品質用 ROE − {P['min_roe']:g}) ÷ ({P['max_roe']:g} − {P['min_roe']:g}), 0, 1) × 100；"
         f"毛利率變化分數 = clamp((毛利率變化 + {P['margin_change_range']:g}) ÷ {2 * P['margin_change_range']:g}, 0, 1) × 100；"
         f"營業費用率變化分數 = clamp(({P['margin_change_range']:g} − 營業費用率變化) ÷ {2 * P['margin_change_range']:g}, 0, 1) × 100；"
         f"營收分數 = clamp((近 3 個月營收年增率 + {P['revenue_yoy_range']:g}) ÷ {2 * P['revenue_yoy_range']:g}, 0, 1) × 100；"
         f"趨勢分數 = 三者平均；總分 = 估值分數 × {W['估值']:g} + 品質分數 × {W['品質']:g} + 趨勢分數 × {W['趨勢']:g}。"
         "各分數四捨五入到小數第 2 位，總分以四捨五入後的分數計算；"
         f"近 3 個完整年度不齊全時品質分數上限 {P['partial_quality_cap']:g}"),
        ("價值陷阱上限", f"趨勢分數 < {P['trend_floor']:g} 時，總分上限 = {P['cap_at_zero']:g} + {sc.cap_span():g} × (趨勢分數 ÷ {P['trend_floor']:g})³，"
         "四捨五入到小數第 2 位，總分 = min(依公式計算的總分, 總分上限)；"
         f"{sc.cap_span():g} = {sc.cap_at_floor():g} − {P['cap_at_zero']:g}，{sc.cap_at_floor():g} 為估值與品質分數都是 100、"
         f"趨勢分數 {P['trend_floor']:g} 時的總分，使上限與不設上限的情況連續銜接；上限生效時列出上限前的總分"),
        ("風險標記", f"不影響分數與排名。自由現金流為負：近 4 季自由現金流 ≤ 0；負債比偏高：最新一季負債比率 > {P['max_debt_ratio']:g}%；"
         f"ROE 下降：近 4 季 ROE − 前一年同期近 4 季 ROE ≤ −{-P['roe_drop']:g} 個百分點；"
         f"業外收益占比高：近 4 季稅後淨利 ÷ 營業利益 ≥ {P['ni_to_oi']:g}（以稅率 20% 估算，約三分之一的稅前淨利來自營業外收入）；"
         f"獲利高於長期水準：近 4 季 ROE − 近 3 個完整年度 ROE 平均 ≥ {P['long_run_gap']:g} 個百分點；"
         "判斷所需數值缺值時為「無法判斷」"),
        ("風險等級", "依序判斷，不影響分數與排名：2 個以上風險標記成立為「高」；1 個標記成立、有標記無法判斷，"
         f"或近 {P['turnover_days']} 日成交金額中位數（四捨五入到萬元）< {_wan(P['low_liquidity_turnover'])}為「中」；其餘為「低」"),
        ("排序", f"依總分由高到低，同分依代號由小到大；前 {cfg.top} 名列入排序，其餘列為其他評分候選"),
    ]
RISK_CLASS = {"低": "low", "中": "mid", "高": "high"}
QUOTA_REASON = "FinMind 請求額度已用完"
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
    turnover: DailyTurnover
    universe: sc.Universe
    stage1: sc.Stage1
    candidates: list[sc.Candidate]  # 已檢查的公司，依檢查順序
    over_limit: int  # 超過第二段檢查上限、未進入第二段的家數
    not_checked: list[sc.Stage1Row] = field(default_factory=list)  # 因額度用完而未檢查的公司
    finmind: dict[str, dict[str, DatasetResult]] = field(default_factory=dict)  # 代號 → 資料集 → 結果
    base_note: str | None = None  # 篩選基準日退回前一個交易日的說明
    tentative: bool = False  # FinMind 額度用完，排名為暫定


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
        ("low_turnover", f"初篩排除：{sc.LOW_TURNOVER}", s1.count(sc.LOW_TURNOVER)),
        ("operating_loss", f"初篩排除：{sc.OPERATING_LOSS}", s1.count(sc.OPERATING_LOSS)),
        ("no_operating_income", f"初篩排除：{sc.NO_OPERATING_INCOME}", s1.count(sc.NO_OPERATING_INCOME)),
        ("no_income", f"初篩排除：{sc.NO_INCOME}", s1.count(sc.NO_INCOME)),
        *((USER_KEYS[r], f"初篩排除：{r}", s1.count(r)) for r in sc.active_user_reasons(s1.config)),
        ("not_cheap", f"初篩排除：{sc.NOT_CHEAP}", s1.count(sc.NOT_CHEAP)),
        ("passed", "通過初篩", len(s1.passed)),
        ("checked", "已檢查", len(cands)),
        ("over_limit", "超過第二段檢查上限", inp.over_limit),
        ("not_checked", f"未檢查：{QUOTA_REASON}", len(inp.not_checked)),
        ("excluded_oi_ttm", f"第二段排除：{sc.OPERATING_LOSS_TTM}", reasons[sc.OPERATING_LOSS_TTM]),
        ("excluded_net_loss", f"第二段排除：{sc.NET_LOSS_TTM}", reasons[sc.NET_LOSS_TTM]),
        ("excluded_roe", f"第二段排除：{sc.LOW_ROE}", reasons[sc.LOW_ROE]),
        ("excluded_cash", f"第二段排除：{sc.LOW_CASH_QUALITY}", reasons[sc.LOW_CASH_QUALITY]),
        ("unscored", "未評分", status[sc.UNSCORED]),
        ("scored", "評分", status[sc.SCORED]),
    ]


class FunnelMismatchError(RuntimeError):
    """漏斗家數的關係不成立；代表程式錯誤，不產生報告。"""


# 漏斗的分組；funnel() 新增排除原因時要加入對應的組，test_funnel_keys_grouped 會檢查
USER_KEYS = {
    sc.INDUSTRY_FILTERED: "industry_filtered", sc.NO_PRICE: "no_price", sc.PRICE_OUT_OF_RANGE: "price_out_of_range",
    sc.PER_ABOVE_MAX: "per_above_max", sc.LOW_YIELD: "low_yield",
}
STAGE1_EXCLUDED = ("no_per", "no_pbr", "low_turnover", "operating_loss", "no_operating_income", "no_income", *USER_KEYS.values(), "not_cheap")
STAGE2_EXCLUDED = ("excluded_oi_ttm", "excluded_net_loss", "excluded_roe", "excluded_cash")
FUNNEL_RELATIONS = [
    ("上市公司清單", "listed", "排除金融保險業、存託憑證與篩選範圍合計", ("excluded_financial", "excluded_dr", "scope")),
    ("篩選範圍", "scope", "初篩排除與通過初篩合計", (*STAGE1_EXCLUDED, "passed")),
    # 已檢查、超過上限、未檢查是把排序後的通過者切成三段，這個關係由構造保證，用來防止日後改動破壞切分
    ("通過初篩", "passed", "已檢查、超過第二段檢查上限、未檢查合計", ("checked", "over_limit", "not_checked")),
    ("已檢查", "checked", "第二段排除、未評分、評分合計", (*STAGE2_EXCLUDED, "unscored", "scored")),
]


def check_funnel(rows: list[tuple[str, str, int]]) -> None:
    """依 screen-report「漏斗家數勾稽」檢查四個關係；不成立時拋出 FunnelMismatchError，列出每個不成立的關係。"""
    n = {key: count for key, _, count in rows}
    # 只有未設定的使用者篩選條件不在漏斗中，以 0 計；其餘項目缺漏時拋出 KeyError，避免漏列卻剛好為 0 而沒發現
    get = lambda k: n.get(k, 0) if k in USER_KEYS.values() else n[k]  # noqa: E731
    errors = [
        f"{label} {n[key]} 家 ≠ {parts_label} {sum(get(k) for k in parts)} 家"
        for label, key, parts_label, parts in FUNNEL_RELATIONS
        if n[key] != sum(get(k) for k in parts)
    ]
    if errors:
        raise FunnelMismatchError("漏斗家數不一致：" + "；".join(errors))


def candidate_row(c: sc.Candidate) -> dict:
    m, r, row = c.metrics or sc.Metrics(), c.result, c.row
    return {
        "rank": c.rank, "code": c.code, "name": row.name, "industry": row.industry,
        "score": r.score, "score_val": r.score_val, "score_quality": r.score_quality, "score_trend": r.score_trend,
        "per": row.per, "pbr": row.pbr, "per_median": row.per_median, "pbr_median": row.pbr_median, "rel_val": row.rel_val,
        "rel_val_avg": row.rel_val_avg, "close": row.close, "close_date": row.close_date, "dividend_yield": row.dividend_yield,
        "per_pct_10y": m.per_pct_10y, "pbr_pct_10y": m.pbr_pct_10y, "per_date": m.per_date,
        "roe": m.roe, "roe_3y_avg": m.roe_3y_avg, "roe_quality": m.roe_quality, "roe_years_note": m.roe_years_note,
        "roe_years_used": m.roe_years_used, "roe_change": m.roe_change, "ocf_to_profit": m.ocf_to_profit,
        "ocf": m.ocf, "operating_income": m.operating_income, "net_income": m.net_income,
        "gross_margin": m.gross_margin, "operating_margin": m.operating_margin, "opex_ratio": m.opex_ratio,
        "gm_change": m.gm_change, "opex_change": m.opex_change, "quarter_end": m.quarter_end,
        "revenue_3m_yoy": m.revenue_3m_yoy, "revenue_month": m.revenue_month,
        "turnover_median20": sc.turnover_wan(row.turnover_median),
        "fcf": m.fcf, "debt_ratio": m.debt_ratio, "ni_to_oi": m.ni_to_oi,
        "score_raw": r.score_raw, "cap": r.cap, "capped": r.capped, "quality_capped": r.quality_capped,
        "flags": c.flags, "flag_names": sc.flag_names(c.flags),
        "flag_count": sum(f.status == sc.YES for f in c.flags),
        "roe_gap": m.roe_gap, "risk_level": c.risk[0] if c.risk else None, "risk_reason": c.risk[1] if c.risk else None,
        "risk_class": RISK_CLASS.get(c.risk[0]) if c.risk else None,
        "status": r.status, "reason": r.reason,
    }


def unscored_reason(results: dict[str, DatasetResult]) -> str | None:
    """第二段的資料集無法取得時的未評分原因；全部成功時為 None。任一資料集額度用完時優先回報額度用完，提示重新執行。"""
    failed = [res for res in results.values() if not res.ok]
    if any(res.status is DatasetStatus.UNAVAILABLE_QUOTA for res in failed):
        return QUOTA_REASON
    return f"{failed[0].name}無法取得：{failed[0].reason}" if failed else None


def quota_counts(inp: ScreenInput) -> str:
    """額度用完時受影響的家數，例如「1 家未評分、49 家未檢查」；0 家的部分不列出。"""
    unscored = sum(c.result.reason == QUOTA_REASON for c in inp.candidates)
    parts = [f"{unscored} 家未評分"] if unscored else []
    if inp.not_checked:
        parts.append(f"{len(inp.not_checked)} 家未檢查")
    return "、".join(parts)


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
    v = inp.turnover
    out.append({"name": f"每日收盤行情（{len(v.turnover)} 個交易日）", "source": v.meta.source, "latest_date": v.meta.latest_date,
                "fetched_at": v.meta.fetched_at, "start": v.meta.start_date, "end": v.meta.end_date,
                "status": daily_status(v)})
    out.append(finmind_row(inp))
    return out


def finmind_row(inp: ScreenInput) -> dict:
    """第二段 FinMind 資料：成功取得的資料集中最早與最晚的取得時間、來自快取與無法取得的資料集數；沒有候選股時為「未請求」。"""
    row = {"name": "FinMind 第二段資料", "finmind": True, "source": "FinMind 免費方案（帶 data_id 查詢）", "latest_date": None,
           "fetched_at": None, "fetched_text": None, "start": None, "end": None, "status": "未請求"}
    results = [r for per_code in inp.finmind.values() for r in per_code.values()]
    if not results:
        return row
    got = [r for r in results if r.ok and r.meta.fetched_at is not None]
    failed = len(results) - len(got)
    if got:
        times = sorted(r.meta.fetched_at for r in got)
        row["fetched_text"] = f"{times[0]:%Y-%m-%d %H:%M} ～ {times[-1]:%Y-%m-%d %H:%M}"
    row["status"] = f"共 {len(got)} 個資料集，來自快取 {sum(r.meta.from_cache for r in got)} 個" + (f"；無法取得 {failed} 個" if failed else "")
    return row


def daily_status(v: DailyTurnover) -> str:
    text = f"{len(v.turnover)} 日" + success_text(v.meta.from_cache, v.meta.fetched_at, None)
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
    """篩選報告的 context；漏斗家數不一致時拋出 FunnelMismatchError。"""
    rows = funnel(inp)
    check_funnel(rows)
    ranked = [c for c in inp.candidates if c.rank is not None]
    ranked.sort(key=lambda c: c.rank)
    cfg = inp.stage1.config
    top, rest = ranked[: cfg.top], ranked[cfg.top:]
    others = [candidate_row(c) for c in sorted((c for c in inp.candidates if c.rank is None), key=lambda c: (c.result.status, c.code))]
    others += [{"code": r.code, "name": r.name, "status": "未檢查", "reason": QUOTA_REASON} for r in inp.not_checked]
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
        "params": sc.param_labels(),
        "exclusions": [(sc.EXCLUDED_INDUSTRIES[k], inp.universe.excluded.get(k, 0), EXCLUSION_REASONS[k]) for k in sc.EXCLUDED_INDUSTRIES],
        "fallback_industries": inp.stage1.fallback_industries,
        "market_median": inp.stage1.market,
        "funnel": rows,
        "top": [candidate_row(c) for c in top],
        "rest": [candidate_row(c) for c in rest],
        "others": others,
        "tentative": inp.tentative,
        "quota_counts": quota_counts(inp),
        "not_checked_count": len(inp.not_checked),
        "not_checked_note": not_checked_note(),
        "source_note": SOURCE_NOTE,
        "scope_note": SCOPE_NOTE,
        "cheap_note": CHEAP_NOTE,
        "version_note": VERSION_NOTE,
        "datasets": datasets(inp),
        "finmind_datasets": FINMIND_LABELS,
        "formulas": formulas(cfg),
        "top_n": cfg.top,
        "config_path": cfg.path,
        "config": cfg.as_dict(),
        "config_rows": config_rows(cfg),
        "turnover_days": inp.stage1.days,
        "trend_floor": sc.PARAMS["trend_floor"],
        "quality_cap": sc.PARAMS["partial_quality_cap"],
        "max_scored": sc.PARAMS["max_scored"],
        "min_industry_size": sc.PARAMS["min_industry_size"],
        "weights_text": "／".join(f"{v:.0%}" for v in sc.PARAMS["weights"].values()),
        "max_checked": sc.PARAMS["max_checked"],
        "min_valuation_years": sc.PARAMS["min_valuation_years"],
    }


def config_rows(cfg: ScreenConfig) -> list[tuple[str, str, str]]:
    """篩選設定表：(設定名稱, 使用的值, 來源)；未設定的上下限為「不限」。"""
    return [
        (name, screen_config.display(cfg, attr, unit), "設定檔" if name in cfg.explicit else "預設")
        for name, attr, unit in screen_config.ITEMS
    ]


def render(context: dict) -> str:
    return _env().get_template("screen.html.j2").render(**context)
