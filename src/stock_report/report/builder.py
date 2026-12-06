"""把資料集與計算結果整理成樣板用的 view model，並輸出 HTML。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape

from stock_report.data import finmind as fm
from stock_report.data.models import DatasetResult, SourceMeta, success_text
from stock_report.data.twse import LISTING_SOURCE, ListedCompany, SectorCloses
from stock_report.dates import years_before
from stock_report.metrics import chips, financial_statements, fundamentals, market_context, peers, technical
from stock_report.numbers import to_float
from stock_report.report import charts

DISCLAIMER = "本報告僅整理公開資料與依公式計算之數值，不構成投資建議。"
CHART_DAYS = 120
WEEKLY_CHART_WEEKS = 40
DETAIL_DAYS = 20

FORMULAS = [
    ("漲跌幅", "漲跌幅(%) = 漲跌 ÷ (收盤價 − 漲跌) × 100；不比價日（漲跌欄位為 X）為缺值"),
    ("簡單移動平均 MA_n", "MA_n(t) = (C(t) + … + C(t−n+1)) ÷ n，n = 5、20、60、120、240；交易日不足 n 時為缺值"),
    ("日 KD(9,3,3)", "RSV = (C − L9) ÷ (H9 − L9) × 100；K = 2/3 × 前日K + 1/3 × RSV；D = 2/3 × 前日D + 1/3 × K；"
     "L9、H9 為最近 9 日最低價最小值與最高價最大值；H9 = L9 時 RSV = 50；第一個 RSV 有值時 K、D 以 50 起算"),
    ("週 K 合成", "同一週（星期一至星期日）的交易日：開盤取第一日開盤價、最高取最大值、最低取最小值、收盤取最後一日收盤價、成交量加總；"
     "執行當下未到該週星期五 14:30 時標示本週未完成"),
    ("週 KD(9,3,3)", "以週 K 計算，公式與日 KD 相同，RSV 期間為 9 週"),
    ("MACD(12,26,9)", "EMA_n(t) = EMA_n(t−1) + α × (X(t) − EMA_n(t−1))，α = 2 ÷ (n + 1)，第一個值為前 n 個值的簡單平均；"
     "DIF = EMA12(C) − EMA26(C)；DEA = EMA9(DIF)；OSC = DIF − DEA"),
    ("RSI(6)、RSI(12)", "U = max(C(t) − C(t−1), 0)，D = max(C(t−1) − C(t), 0)；AU(t) = (AU(t−1) × (N−1) + U(t)) ÷ N，AD 同理；"
     "第一組 AU、AD 為前 N 個 U、D 的簡單平均；RSI = AU ÷ (AU + AD) × 100；AU、AD 都為 0 時 RSI = 50"),
    ("乖離", "乖離(%) = (C − MA) ÷ MA × 100"),
    ("前高前低", "最近 20／60／240 個交易日的最高價與最低價，同值取最近一次的日期"),
    ("成交量分布", "最近 120 個交易日，將區間最低價到最高價等分 20 格；每日成交股數依 [最低價, 最高價] 與各格重疊長度按比例分配，"
     "最高價等於最低價時全數歸入該價格所在的格"),
    ("三大法人分類", "外資 = Foreign_Investor + Foreign_Dealer_Self；投信 = Investment_Trust；"
     "自營商 = Dealer_self + Dealer_Hedging（同日無拆分項時改用 Dealer）"),
    ("買賣超張數", "買賣超股數 = 買進股數 − 賣出股數；張數 = 股數 ÷ 1000 四捨五入；累計張數先加總股數再換算"),
    ("買賣超推估金額", chips.AMOUNT_FORMULA),
    ("連續買賣超天數", "從最新交易日往前數連續同方向的交易日數，遇到 0 或方向相反即停止"),
    ("融資融券增減", "增減(t) = 今日餘額(t) − 今日餘額(前一交易日)；N 日變化 = 餘額(t) − 餘額(t−N)"),
    ("融資使用率、券資比", "融資使用率(%) = 融資餘額 ÷ 融資限額 × 100；券資比(%) = 融券餘額 ÷ 融資餘額 × 100"),
    ("月營收成長率", "月增率(%) = (R(m) − R(m−1)) ÷ R(m−1) × 100；年增率(%) = (R(m) − R(m−12)) ÷ R(m−12) × 100；分母不存在或 ≤ 0 時為缺值"),
    ("累計營收年增率", "今年累計年增率：今年 1 月至 m 月合計對去年同期；近 12 個月年增率：最近 12 個月合計對再往前 12 個月；月份缺漏時為缺值"),
    ("估值區間", "近 3 年與近 10 年兩組區間並列，皆以報告基準日往前推；各區間的最小值、最大值、中位數；"
     "百分位(%) = 區間內小於或等於最新值的交易日數 ÷ 區間內有效交易日數 × 100；本益比為 0 或缺值的交易日排除並分別標註天數；"
     "實際起始日晚於區間起點超過 14 個日曆日時標註資料不足。本益比、股價淨值比、殖利率的算法由資料來源定義，本報告不重算"),
    ("股利彙總", "現金股利 = 盈餘配息 + 公積配息；股票股利 = 盈餘配股 + 公積配股；同一所屬年度的多次配發合併"),
    ("外資持股比例", "來源值 = FinMind ForeignInvestmentSharesRatio；" + chips.FOREIGN_ESTIMATE_FORMULA),
    ("借券賣出", "借券賣出餘額（張）= SBLShortSalesCurrentDayBalance ÷ 1000；日增減與 N 日變化以餘額相減；"
     + chips.SBL_SHARE_FORMULA + "；借券賣出 ÷ 融券 = 同日借券賣出餘額 ÷ 融券餘額"),
    ("現金流量表單季換算", "第 1 季 = 第 1 季累計值；第 n 季 = 第 n 季累計值 − 同年度第 n−1 季累計值（n = 2～4）；上一季缺值時為缺值"),
    ("近 4 季與年度合計", "近 4 季 = 最新 4 個連續季度的單季值加總；年度 = 同年度 4 季加總；任一季缺值時為缺值"),
    ("獲利能力", "毛利率 = 營業毛利 ÷ 營業收入 × 100；營業利益率 = 營業利益 ÷ 營業收入 × 100；稅後淨利率 = 稅後淨利 ÷ 營業收入 × 100"),
    ("ROE、ROA", "ROE = 期間歸屬母公司淨利 ÷ 平均歸屬母公司權益 × 100；ROA = 期間稅後淨利 ÷ 平均資產總額 × 100；"
     "平均值 =（期末季末值 + 期初前一季末值）÷ 2，近 4 季取最新季末與 4 季前季末，年度取當年底與前一年底"),
    ("財務結構", "負債比率 = 負債總額 ÷ 資產總額 × 100；流動比率 = 流動資產 ÷ 流動負債 × 100；現金占總資產比例 = 現金及約當現金 ÷ 資產總額 × 100"),
    ("現金流指標", "資本支出 = −取得不動產、廠房及設備；自由現金流 = 營業現金流 − 資本支出；營業現金流 ÷ 稅後淨利（近 4 季，稅後淨利 ≤ 0 時不適用）"),
    ("存貨與應收帳款", "季增率 =（本季末 − 上一季末）÷ 上一季末 × 100；年增率 =（本季末 − 4 季前季末）÷ 4 季前季末 × 100"),
    ("期末現金核對", "現金流量表期末現金與資產負債表現金及約當現金差額超過 1,000 元時揭露；比率計算採用資產負債表數值"),
    ("金融保險業", "毛利率、營業利益率、流動比率、存貨、應收帳款與各項現金流指標" + financial_statements.FINANCIAL_NA_REASON),
    ("交易日", "以加權指數月資料中有收盤指數的日期為準；往前第 N 個交易日 = 自報告基準日往前數第 N 個有收盤指數的日期（N = 5、20、60、120）"),
    ("區間漲跌幅", "（報告基準日收盤 − 往前第 N 個交易日收盤）÷ 往前第 N 個交易日收盤 × 100；個股取未還原收盤價，該日無成交時取之前最近一個有成交的收盤；"
     "大盤與類股取價格指數收盤"),
    ("相對大盤、相對類股", "相對大盤（百分點）= 個股區間漲跌幅 − 大盤區間漲跌幅；相對類股（百分點）= 個股區間漲跌幅 − 類股區間漲跌幅；以四捨五入後的漲跌幅相減"),
    ("類股對照", "依證交所產業別代碼對應類股指數，不使用電子工業類、化學生技醫療類等合併類別；無對應類股的產業別只和大盤比較"),
    ("推估市值", peers.MARKET_CAP_FORMULA),
    ("同業挑選", "同一產業別的其他上市公司，依推估市值由大到小取前 5 家，市值相同時依代號；無收盤價或無已發行股數者不參與排名。"
     "比較項目沿用本股的公式：近 4 季毛利率、營業利益率、ROE，最新本益比、股價淨值比，最新月營收年增率"),
]


def _clean(row: dict) -> dict:
    """把 NaN／NA 轉成 None，讓樣板一律以 None 判斷缺值。"""
    return {k: (None if not isinstance(v, (str, list)) and _isna(v) else v) for k, v in row.items()}


def _isna(v: Any) -> bool:
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def source_block(result: DatasetResult) -> dict:
    return {
        "ok": result.ok,
        "source": result.meta.source,
        "latest_date": result.meta.latest_date,
        # 顯示用的資料日期文字；預設為 latest_date，個別區塊可另外指定
        "date_label": None,
        "reason": result.reason,
        "raw": result.meta.error_message,
        # 使用過期快取時的狀態文字；以 stale_reason 判斷，不搜尋顯示文字
        "stale": result.status_text if result.meta.stale_reason else None,
    }


def _missing_ma(n: int, available: int) -> str:
    return f"資料不足 {n} 個交易日（目前 {available} 日）"


@dataclass
class PeerData:
    candidate: peers.Candidate
    results: dict[str, DatasetResult]


@dataclass
class MarketData:
    """大盤與類股、同業比較所需的資料；未取得的部分為 None。"""

    taiex: DatasetResult | None = None
    sector_name: str | None = None
    sector: SectorCloses | None = None
    sector_skipped: str | None = None  # 有對應類股卻沒有請求類股指數的原因
    closes: DatasetResult | None = None  # 全市場當日收盤行情
    candidates: peers.Candidates | None = None
    self_candidate: peers.Candidate | None = None
    peers: list[PeerData] = field(default_factory=list)


@dataclass
class ReportInput:
    code: str
    company: ListedCompany
    prices: DatasetResult
    finmind: dict[str, DatasetResult]
    now: datetime
    listing_status: str = "成功"
    market: MarketData | None = None


def _price_section(inp: ReportInput, daily: pd.DataFrame) -> dict:
    last = daily.iloc[-1]
    available = len(daily)
    ma_rows = []
    for n in technical.MA_PERIODS:
        v = to_float(last[f"MA{n}"])
        ma_rows.append(
            {
                "name": f"MA{n}",
                "value": v,
                "bias": technical.bias(float(last["close"]), v),
                "missing": None if v is not None else _missing_ma(n, available),
            }
        )
    weekly = technical.weekly_indicators(daily, inp.now)
    wlast = weekly.iloc[-1]
    window = daily.tail(CHART_DAYS)
    markers = {}
    for r in window.itertuples():
        reasons = []
        if r.not_comparable:
            reasons.append("不比價")
        if r.has_note:
            reasons.append(f"註記 {r.note}")
        if reasons:
            markers[r.date] = "、".join(reasons)
    wwin = weekly.tail(WEEKLY_CHART_WEEKS)
    return {
        "ma_rows": ma_rows,
        "kd": {"K": to_float(last["K"]), "D": to_float(last["D"])},
        "macd": {k: to_float(last[k]) for k in ("DIF", "DEA", "OSC")},
        "rsi": {f"RSI{n}": to_float(last[f"RSI{n}"]) for n in technical.RSI_PERIODS},
        "weekly": {
            "K": to_float(wlast["K"]),
            "D": to_float(wlast["D"]),
            "week": wlast["week"],
            "last_date": wlast["last_date"],
            "incomplete": bool(wlast["incomplete"]),
        },
        "markers": sorted(markers.items()),
        "chart_days": len(window),
        "charts": {
            "candles": charts.candles(window, markers),
            "volume": charts.volume_bars(window),
            "kd": charts.lines(window["date"].tolist(), {"K": (window["K"], "--line1"), "D": (window["D"], "--line2")}, 0, 100, "日 KD"),
            "macd": charts.macd_chart(window),
            "rsi": charts.lines(
                window["date"].tolist(), {"RSI6": (window["RSI6"], "--line1"), "RSI12": (window["RSI12"], "--line2")}, 0, 100, "RSI"
            ),
            "weekly_kd": charts.lines(
                wwin["week"].tolist(), {"K": (wwin["K"], "--line1"), "D": (wwin["D"], "--line2")}, 0, 100, "週 KD", every=8
            ),
        },
    }


def _reference_section(daily: pd.DataFrame) -> dict:
    vp = technical.volume_profile(daily)
    return {
        "high_low": [technical.high_low(daily, n) for n in (20, 60, 240)],
        "volume_profile": vp,
        "vp_top": [] if vp is None else [
            {"low": r.low, "high": r.high, "lots": r.volume / 1000, "rank": i + 1} for i, r in enumerate(vp.top.itertuples())
        ],
        "vp_rows": [] if vp is None else [
            {"low": r.low, "high": r.high, "lots": r.volume / 1000} for r in vp.bins.iloc[::-1].itertuples()
        ],
    }


def _institutional_section(result: DatasetResult, daily: pd.DataFrame) -> dict:
    out = {"source": source_block(result)}
    if not result.ok or result.frame.empty:
        return out
    inst = chips.classify(result.frame)
    table = chips.with_amounts(inst.daily, daily)
    rows = []
    for r in table.tail(DETAIL_DAYS).iloc[::-1].itertuples():
        rec = r._asdict()
        rows.append(
            {
                "date": r.date,
                **{g: chips.to_lots(rec[g]) for g in ("外資", "投信", "自營商")},
                "合計": chips.to_lots(r.合計),
                "合計_金額": to_float(rec["合計_金額"]),
            }
        )
    out.update(
        rows=rows,
        cumulative=[chips.cumulative(table, n) for n in (5, 20, 60)],
        streaks={g: chips.streak(inst.daily[g]) for g in ("外資", "投信", "自營商")},
        unknown=inst.unknown_names,
        groups=chips.GROUPS,
    )
    return out


def _margin_section(result: DatasetResult) -> dict:
    out = {"source": source_block(result)}
    if not result.ok or result.frame.empty:
        return out
    table = chips.margin_table(result.frame)
    last = table.iloc[-1]
    out.update(
        rows=[_clean(r._asdict()) for r in table.tail(DETAIL_DAYS).iloc[::-1].itertuples()],
        changes=[chips.margin_change(table, n) for n in (5, 20)],
        usage=to_float(last["margin_usage"]),
        ratio=to_float(last["short_margin_ratio"]),
        no_margin=to_float(last["margin_balance"]) == 0,
        last_date=last["date"],
    )
    return out


def _revenue_section(result: DatasetResult) -> dict:
    out = {"source": source_block(result)}
    if not result.ok or result.frame.empty:
        return out
    table = fundamentals.revenue_table(result.frame)
    if not table.empty:
        # FinMind 的 date 欄位是營收月份的次月，來源列改標營收所屬月份，避免誤讀
        latest = table.iloc[0]
        out["source"]["date_label"] = f"{int(latest['year'])}-{int(latest['month']):02d}（營收所屬月份）"
    recent = table.head(24)
    chrono = recent.iloc[::-1]
    out.update(
        rows=[_clean(r._asdict()) for r in recent.itertuples()],
        cumulative=fundamentals.cumulative_revenue(table),
        chart=charts.revenue_bars(
            [f"{r.year}-{r.month:02d}" for r in chrono.itertuples()], [r.revenue / 1e8 for r in chrono.itertuples()]
        ),
    )
    return out


def _valuation_section(result: DatasetResult, base_date: date) -> dict:
    out = {"source": source_block(result)}
    if not result.ok or result.frame.empty:
        return out
    stats = fundamentals.valuation(result.frame, base_date)
    out["rows"] = [
        ("本益比", stats["PER"], "倍"),
        ("股價淨值比", stats["PBR"], "倍"),
        ("殖利率", stats["dividend_yield"], "%"),
    ]
    out["windows"] = []
    for key, n in fundamentals.VALUATION_WINDOWS.items():
        window_start = years_before(base_date, n)
        actual = stats["PER"][key].start_date
        late = actual if fundamentals.start_is_late(actual, window_start) else None
        out["windows"].append((key, f"近 {n} 年", late))
    return out


def _foreign_section(result: DatasetResult, company: ListedCompany) -> dict:
    out = {"source": source_block(result), "formula": chips.FOREIGN_ESTIMATE_FORMULA}
    if not result.ok or result.frame.empty:
        return out
    out["holding"] = chips.foreign_holding(result.frame, company.shares_issued, company.as_of)
    return out


def _sbl_section(result: DatasetResult, company: ListedCompany) -> dict:
    out = {"source": source_block(result), "formula": chips.SBL_SHARE_FORMULA}
    if not result.ok or result.frame.empty:
        return out
    table = chips.sbl_table(result.frame)
    out.update(
        rows=[_clean(r._asdict()) for r in table.tail(DETAIL_DAYS).iloc[::-1].itertuples()],
        changes=[chips.sbl_change(table, n) for n in (5, 20)],
        relative=chips.sbl_relative(table, company.shares_issued),
        latest_lots=table.iloc[-1]["sbl_lots"],
        shares_issued=company.shares_issued,
        shares_as_of=company.as_of,
    )
    return out


def _financial_section(inp: ReportInput) -> dict:
    results = {"損益表": inp.finmind[fm.INCOME], "資產負債表": inp.finmind[fm.BALANCE], "現金流量表": inp.finmind[fm.CASH_FLOW]}
    frames = [r.frame if r.ok and not r.frame.empty else None for r in results.values()]
    reasons = {k: (None if r.ok and not r.frame.empty else (r.reason or "查無資料")) for k, r in results.items()}
    is_financial = inp.company.is_financial
    q = financial_statements.quarterly(*frames)
    return {
        "sources": [source_block(r) for r in results.values()],
        "reasons": reasons,
        "is_financial": is_financial,
        "na_reason": financial_statements.FINANCIAL_NA_REASON,
        "ttm": financial_statements.ttm(q, is_financial),
        "quarters": financial_statements.quarter_table(q, is_financial),
        "annual": financial_statements.annual(q, is_financial),
        "working_capital": financial_statements.working_capital(q, is_financial),
        "cash_mismatches": financial_statements.cash_check(q, is_financial),
        "cash_check_na": financial_statements.CASH_CHECK_NA_REASON,
    }


def _meta_block(source: str, meta: SourceMeta, ok: bool, reason: str | None = None) -> dict:
    """非 DatasetResult 的資料（例如類股指數）的來源列。"""
    return {
        "ok": ok, "source": source, "latest_date": meta.latest_date, "date_label": None, "reason": reason, "raw": None,
        "stale": success_text(meta.from_cache, meta.fetched_at, meta.stale_reason) if meta.stale_reason else None,
    }


def _market_section(inp: ReportInput, daily: pd.DataFrame) -> dict:
    m = inp.market
    if m is None or m.taiex is None:
        return {"available": False, "reason": "未取得", "sources": []}
    out = {"sources": [source_block(m.taiex)], "sector_name": m.sector_name, "no_sector_note": market_context.NO_SECTOR_NOTE}
    if not m.taiex.ok:
        return {**out, "available": False, "reason": m.taiex.reason}
    base_date = report_base_date(inp.prices)
    ctx = market_context.period_returns(daily, m.taiex.frame, m.sector, base_date)
    if ctx is None:
        return {**out, "available": False, "reason": "加權指數查無報告基準日"}
    if m.sector is not None:
        got_any = any(v is not None for v in m.sector.closes.values())
        reason = None if got_any else next(iter(m.sector.reasons.values()), "查無資料")
        out["sources"].append(_meta_block(m.sector.meta.source, m.sector.meta, got_any, reason))
    out["taiex_notes"] = m.taiex.meta.notes
    window = m.taiex.frame[m.taiex.frame["date"] <= base_date].tail(CHART_DAYS)
    lo, hi = float(window["close"].min()), float(window["close"].max())
    pad = (hi - lo) * 0.05 or 1.0
    out.update(
        available=True,
        rows=ctx.rows,
        chart=charts.lines(window["date"].tolist(), {"加權指數": (window["close"], "--line1")}, lo - pad, hi + pad, "加權指數", every=20),
        chart_days=len(window),
    )
    return out


def _peer_section(inp: ReportInput) -> dict:
    m = inp.market
    out = {"note": peers.PEER_NOTE, "formula": peers.MARKET_CAP_FORMULA, "sources": []}
    if m is None or m.closes is None:
        return {**out, "available": False, "reason": "未取得"}
    out["sources"].append(source_block(m.closes))
    if not m.closes.ok:
        return {**out, "available": False, "reason": f"無法推估市值（{m.closes.reason}）"}
    rows = [peers.peer_row(m.self_candidate, _self_results(inp), inp.company.is_financial, is_self=True)]
    # 同業與本股同一產業別，是否為金融保險業必然相同
    rows += [peers.peer_row(p.candidate, p.results, inp.company.is_financial) for p in m.peers]
    return {
        **out,
        "available": True,
        "rows": rows,
        "has_peers": bool(m.peers),
        "no_close": m.candidates.no_close,
        "no_shares": m.candidates.no_shares,
        "closes_date": m.closes.meta.latest_date,
        "listing_date": inp.company.as_of,
        "na_reason": "金融保險業財報結構不同",
        "has_na": any(r.gross_margin is financial_statements.NOT_APPLICABLE for r in rows),
        "finmind_datasets": list(fm.PEER_DATASETS),
    }


def sector_status(sec: SectorCloses) -> str:
    """類股指數的狀態：全部日期失敗為無法取得，部分失敗為部分取得。"""
    failed = len(sec.reasons)
    if failed and failed == len(sec.closes):
        return f"無法取得：{next(iter(sec.reasons.values()))}"
    if failed:
        return f"部分取得：{failed} 個日期無法取得"
    return success_text(sec.meta.from_cache, sec.meta.fetched_at, sec.meta.stale_reason)


def report_base_date(prices: DatasetResult) -> date:
    """報告基準日：最近一個有成交（收盤價非缺值）的交易日。CLI 與報告共用，避免兩邊算出不同日期。"""
    return technical.prepare(prices.frame)["date"].iloc[-1]


def _self_results(inp: ReportInput) -> dict[str, DatasetResult]:
    """本股的比較項目沿用本股已取得的資料，不另外請求。"""
    return {ds: inp.finmind[ds] for ds in fm.PEER_DATASETS}


def _dividend_section(result: DatasetResult) -> dict:
    out = {"source": source_block(result)}
    if not result.ok or result.frame.empty:
        return out
    out["rows"] = fundamentals.dividend_table(result.frame)
    return out


def build_context(inp: ReportInput) -> dict:
    daily = technical.daily_indicators(technical.prepare(inp.prices.frame))
    last = daily.iloc[-1]
    datasets = [
        {"name": "上市公司清單", "source": LISTING_SOURCE, "latest_date": inp.company.as_of, "fetched_at": None,
         "start": None, "end": None, "status": inp.listing_status},
    ]
    extra = []
    if inp.market is not None:
        extra = [r for r in (inp.market.taiex, inp.market.closes) if r is not None]
    for res in [inp.prices, *inp.finmind.values(), *extra]:
        datasets.append(
            {"name": res.name, "source": res.meta.source, "latest_date": res.meta.latest_date,
             "fetched_at": res.meta.fetched_at, "start": res.meta.start_date, "end": res.meta.end_date,
             "status": res.status_text}
        )
    if inp.market is not None and inp.market.sector is not None:
        sec = inp.market.sector
        status = sector_status(sec)
        datasets.append(
            {"name": f"類股指數（{sec.index_name}）", "source": sec.meta.source, "latest_date": sec.meta.latest_date,
             "fetched_at": sec.meta.fetched_at, "start": sec.meta.start_date, "end": sec.meta.end_date, "status": status}
        )
    return {
        "disclaimer": DISCLAIMER,
        "code": inp.code,
        "company": inp.company,
        "generated_at": inp.now,
        "base_date": report_base_date(inp.prices),
        "basic": {
            "close": float(last["close"]),
            "change": to_float(last["change"]),
            "change_pct": to_float(last["change_pct"]),
            "not_comparable": bool(last.get("not_comparable", False)),
            "volume_lots": float(last["volume"]) / 1000,
            "data_start": daily["date"].iloc[0],
        },
        "price_source": source_block(inp.prices),
        "price_notes": inp.prices.meta.notes,
        "price": _price_section(inp, daily),
        "reference": _reference_section(daily),
        "institutional": _institutional_section(inp.finmind[fm.INSTITUTIONAL], daily),
        "margin": _margin_section(inp.finmind[fm.MARGIN]),
        "revenue": _revenue_section(inp.finmind[fm.REVENUE]),
        "valuation": _valuation_section(inp.finmind[fm.PER], last["date"]),
        "dividend": _dividend_section(inp.finmind[fm.DIVIDEND]),
        "foreign": _foreign_section(inp.finmind[fm.SHAREHOLDING], inp.company),
        "sbl": _sbl_section(inp.finmind[fm.SHORT_SALE], inp.company),
        "financial": _financial_section(inp),
        "market": _market_section(inp, daily),
        "peers": _peer_section(inp),
        "datasets": datasets,
        "formulas": FORMULAS,
        "amount_formula": chips.AMOUNT_FORMULA,
    }


# ---- 樣板 ----


def fmt_num(v: Any, digits: int = 2, signed: bool = False) -> str:
    n = to_float(v)
    if n is None:
        return "—"
    s = f"{n:+,.{digits}f}" if signed else f"{n:,.{digits}f}"
    return s


def fmt_cell(v: Any, digits: int = 2, suffix: str = "", signed: bool = False) -> str:
    """財報與籌碼延伸欄位：不適用顯示「不適用」，缺值顯示「—」。"""
    if v is financial_statements.NOT_APPLICABLE:
        return "不適用"
    text = fmt_num(v, digits, signed)
    return text if text == "—" else text + suffix


def fmt_yi(v: Any, signed: bool = False) -> str:
    """元換算成億元，四捨五入到小數 2 位；signed 為 True 時加正負號。"""
    if v is financial_statements.NOT_APPLICABLE:
        return "不適用"
    n = to_float(v)
    return fmt_num(None if n is None else n / 1e8, 2, signed)


def css_dir(v: Any) -> str:
    if v is financial_statements.NOT_APPLICABLE:
        return "flat"
    n = to_float(v)
    if n is None or n == 0:
        return "flat"
    return "up" if n > 0 else "down"


def _env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["num"] = fmt_num
    env.filters["dir"] = css_dir
    env.filters["cell"] = fmt_cell
    env.filters["yi"] = fmt_yi
    env.filters["ql"] = lambda d: f"{d.year} Q{(d.month - 1) // 3 + 1}"
    env.tests["na"] = lambda v: v is financial_statements.NOT_APPLICABLE
    return env


def render(context: dict) -> str:
    return _env().get_template("report.html.j2").render(**context)
