"""把資料集與計算結果整理成樣板用的 view model，並輸出 HTML。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape

from stock_report.data import finmind as fm
from stock_report.data.models import DatasetResult
from stock_report.data.twse import LISTING_SOURCE, ListedCompany
from stock_report.metrics import chips, fundamentals, technical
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
    ("估值區間", "近 3 年最小值、最大值、中位數；百分位(%) = 小於或等於最新值的交易日數 ÷ 有效交易日數 × 100；本益比為 0 或缺值的交易日排除。"
     "本益比、股價淨值比、殖利率的算法由資料來源定義，本報告不重算"),
    ("股利彙總", "現金股利 = 盈餘配息 + 公積配息；股票股利 = 盈餘配股 + 公積配股；同一所屬年度的多次配發合併"),
]


def _num(v: Any) -> float | None:
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    f = float(v)
    return None if math.isnan(f) else f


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
class ReportInput:
    code: str
    company: ListedCompany
    prices: DatasetResult
    finmind: dict[str, DatasetResult]
    now: datetime
    listing_status: str = "成功"


def _price_section(inp: ReportInput, daily: pd.DataFrame) -> dict:
    last = daily.iloc[-1]
    available = len(daily)
    ma_rows = []
    for n in technical.MA_PERIODS:
        v = _num(last[f"MA{n}"])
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
        "kd": {"K": _num(last["K"]), "D": _num(last["D"])},
        "macd": {k: _num(last[k]) for k in ("DIF", "DEA", "OSC")},
        "rsi": {f"RSI{n}": _num(last[f"RSI{n}"]) for n in technical.RSI_PERIODS},
        "weekly": {
            "K": _num(wlast["K"]),
            "D": _num(wlast["D"]),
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
                "合計_金額": _num(rec["合計_金額"]),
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
        usage=_num(last["margin_usage"]),
        ratio=_num(last["short_margin_ratio"]),
        no_margin=_num(last["margin_balance"]) == 0,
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


def _valuation_section(result: DatasetResult) -> dict:
    out = {"source": source_block(result)}
    if not result.ok or result.frame.empty:
        return out
    stats = fundamentals.valuation(result.frame)
    out["rows"] = [
        ("本益比", stats["PER"], "倍"),
        ("股價淨值比", stats["PBR"], "倍"),
        ("殖利率", stats["dividend_yield"], "%"),
    ]
    return out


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
    for res in [inp.prices, *inp.finmind.values()]:
        datasets.append(
            {"name": res.name, "source": res.meta.source, "latest_date": res.meta.latest_date,
             "fetched_at": res.meta.fetched_at, "start": res.meta.start_date, "end": res.meta.end_date,
             "status": res.status_text}
        )
    return {
        "disclaimer": DISCLAIMER,
        "code": inp.code,
        "company": inp.company,
        "generated_at": inp.now,
        "base_date": last["date"],
        "basic": {
            "close": float(last["close"]),
            "change": _num(last["change"]),
            "change_pct": _num(last["change_pct"]),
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
        "valuation": _valuation_section(inp.finmind[fm.PER]),
        "dividend": _dividend_section(inp.finmind[fm.DIVIDEND]),
        "datasets": datasets,
        "formulas": FORMULAS,
        "amount_formula": chips.AMOUNT_FORMULA,
    }


# ---- 樣板 ----


def fmt_num(v: Any, digits: int = 2, signed: bool = False) -> str:
    n = _num(v)
    if n is None:
        return "—"
    s = f"{n:+,.{digits}f}" if signed else f"{n:,.{digits}f}"
    return s


def css_dir(v: Any) -> str:
    n = _num(v)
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
    env.filters["yi"] = lambda v: fmt_num(None if _num(v) is None else _num(v) / 1e8, 2, signed=True)
    return env


def render(context: dict) -> str:
    return _env().get_template("report.html.j2").render(**context)
