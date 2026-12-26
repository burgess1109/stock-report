"""facts.json：AI 與 Python 之間的事實契約。代號清單見 openspec/specs/ai-analysis/spec.md。

所有值都取自 build_context() 的結果，與報告 HTML 使用同一份計算結果；數值依報告的顯示精度四捨五入。
"""

from __future__ import annotations

import functools
import hashlib
import itertools
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from stock_report.data.twse import STOCK_DAY_SOURCE
from stock_report.metrics.financial_statements import NOT_APPLICABLE
from stock_report.numbers import to_float

SCHEMA_VERSION = 1
# 篩選的 facts.json 自己的版本；篩選代號改變時提高，不影響個股報告
SCREEN_SCHEMA_VERSION = 3
NA_NOTE = "不適用（金融保險業財報結構不同）"

# 代號樣板：<x> 依右側的值展開；與 spec 的四個代號群組一致（測試會比對）
_PATTERNS: list[tuple[str, dict[str, tuple[str, ...]]]] = [
    ("price.close", {}), ("price.change", {}), ("price.change_pct", {}), ("price.volume_lots", {}),
    ("ma.<n>", {"n": ("5", "20", "60", "120", "240")}),
    ("bias.ma<n>", {"n": ("5", "20", "60", "120", "240")}),
    ("kd.daily.k", {}), ("kd.daily.d", {}), ("kd.weekly.k", {}), ("kd.weekly.d", {}),
    ("macd.dif", {}), ("macd.dea", {}), ("macd.osc", {}), ("rsi.6", {}), ("rsi.12", {}),
    ("high.<n>", {"n": ("20", "60", "240")}), ("low.<n>", {"n": ("20", "60", "240")}),
    ("high.<n>.date", {"n": ("20", "60", "240")}), ("low.<n>.date", {"n": ("20", "60", "240")}),
    ("vp.<i>.low", {"i": ("1", "2", "3")}), ("vp.<i>.high", {"i": ("1", "2", "3")}), ("vp.<i>.lots", {"i": ("1", "2", "3")}),
    ("inst.<g>.<n>d", {"g": ("foreign", "trust", "dealer", "total"), "n": ("5", "20", "60")}),
    ("inst.<g>.streak", {"g": ("foreign", "trust", "dealer")}),
    ("margin.balance", {}), ("margin.change_5d", {}), ("margin.change_20d", {}), ("margin.usage", {}), ("short.ratio", {}),
    ("foreign.ratio", {}), ("foreign.ratio_est", {}),
    ("sbl.lots", {}), ("sbl.change_5d", {}), ("sbl.change_20d", {}), ("sbl.share_est", {}), ("sbl.vs_short", {}),
    ("revenue.latest", {}), ("revenue.mom", {}), ("revenue.yoy", {}), ("revenue.ytd_yoy", {}), ("revenue.ttm_yoy", {}),
    ("fin.ttm.<m>", {"m": ("gross_margin", "operating_margin", "net_margin", "roe", "roa", "ocf", "capex", "fcf", "ocf_to_ni")}),
    ("fin.debt_ratio", {}), ("fin.current_ratio", {}), ("fin.cash_to_assets", {}),
    ("val.<v>", {"v": ("per", "pbr", "yield")}),
    ("val.<v>.<s>_<w>", {"v": ("per", "pbr", "yield"), "s": ("min", "median", "max", "pct"), "w": ("3y", "10y")}),
    ("div.latest.year", {}), ("div.latest.cash", {}), ("div.latest.stock", {}),
    ("mkt.<s>.<n>d", {"s": ("stock", "market", "sector", "vs_market", "vs_sector"), "n": ("5", "20", "60", "120")}),
]
PEER_METRICS = ("market_cap", "gross_margin", "operating_margin", "roe", "per", "pbr", "revenue_yoy")


def expand(pattern: str, variables: dict[str, tuple[str, ...]]) -> list[str]:
    names = [n for n in variables if f"<{n}>" in pattern]
    out = []
    for combo in itertools.product(*(variables[n] for n in names)):
        key = pattern
        for n, v in zip(names, combo):
            key = key.replace(f"<{n}>", v)
        out.append(key)
    return out


@functools.cache
def static_fact_keys() -> tuple[str, ...]:
    """不含 peer.<code>.* 的固定代號清單。"""
    return tuple(k for pattern, variables in _PATTERNS for k in expand(pattern, variables))


def facts_path(report: Path) -> Path:
    """報告旁的同名 facts.json：reports/2408_2026-12-04.html → reports/2408_2026-12-04.facts.json。"""
    return report.with_name(report.stem + ".facts.json")


# ---- 單位與格式 ----

_DIGITS = {"元": 2, "%": 2, "倍": 2, "億元": 2, "萬元": 0, "張": 0, "日": 0, "年": 0, "名": 0, "家": 0, "分": 2, "百分點": 2}


def _round(v: Any, unit: str) -> Any:
    f = to_float(v)
    if f is None:
        return None
    digits = _DIGITS.get(unit, 2)
    return int(round(f)) if digits == 0 else round(f, digits)


def format_value(fact: dict) -> str:
    """render 代入時的顯示文字；缺值顯示「—（原因）」。"""
    value, unit = fact.get("value"), fact.get("unit", "")
    if value is None:
        return f"—（{fact.get('note') or '缺值'}）"
    if unit == "日期" or isinstance(value, str):
        return str(value)
    if unit == "年":
        return f"{int(value)} 年"  # 年份不加千分位
    digits = _DIGITS.get(unit, 2)
    text = f"{value:,.{digits}f}"
    if unit == "%":
        return text + "%"
    return f"{text} {unit}".rstrip() if unit else text


# ---- 組裝 ----


class _Facts:
    def __init__(self) -> None:
        self.data: dict[str, dict] = {}

    def put(self, key: str, value: Any, unit: str, as_of: Any, source: str, note: str | None = None) -> None:
        if value is NOT_APPLICABLE:
            value, note = None, NA_NOTE
        if unit == "日期":
            v = value.isoformat() if isinstance(value, date) else value
        elif unit == "文字":
            v = value
        else:
            v = _round(value, unit)
        if v is None and not note:
            note = "缺值"
        self.data[key] = {
            "value": v,
            "unit": unit,
            "date": as_of.isoformat() if isinstance(as_of, (date, datetime)) else as_of,
            "source": source,
            "note": note,
        }

    def missing(self, keys: list[str], unit: str, source: str, note: str) -> None:
        for k in keys:
            self.put(k, None, unit, None, source, note)


def _reason(source_block: dict) -> str:
    return f"無法取得：{source_block.get('reason')}"


def build_facts(context: dict, code: str, name: str, report_name: str, generated_at: datetime) -> dict:
    f = _Facts()
    base = context["base_date"]
    price_src = STOCK_DAY_SOURCE
    basic = context["basic"]

    # 價格與技術面
    change_note = "不比價" if basic["not_comparable"] else None
    f.put("price.close", basic["close"], "元", base, price_src)
    f.put("price.change", basic["change"], "元", base, price_src, change_note)
    f.put("price.change_pct", basic["change_pct"], "%", base, price_src, change_note)
    f.put("price.volume_lots", basic["volume_lots"], "張", base, price_src)
    p = context["price"]
    for row in p["ma_rows"]:
        n = row["name"][2:]
        f.put(f"ma.{n}", row["value"], "元", base, price_src, row["missing"])
        f.put(f"bias.ma{n}", row["bias"], "%", base, price_src, row["missing"])
    f.put("kd.daily.k", p["kd"]["K"], "", base, price_src)
    f.put("kd.daily.d", p["kd"]["D"], "", base, price_src)
    w = p["weekly"]
    week_note = "本週未完成" if w["incomplete"] else None
    f.put("kd.weekly.k", w["K"], "", w["last_date"], price_src, week_note)
    f.put("kd.weekly.d", w["D"], "", w["last_date"], price_src, week_note)
    for k, v in (("dif", "DIF"), ("dea", "DEA"), ("osc", "OSC")):
        f.put(f"macd.{k}", p["macd"][v], "", base, price_src)
    f.put("rsi.6", p["rsi"]["RSI6"], "", base, price_src)
    f.put("rsi.12", p["rsi"]["RSI12"], "", base, price_src)

    ref = context["reference"]
    for hl in ref["high_low"]:
        if hl is None:
            continue
        note = f"近 {hl.days} 個交易日（實際 {hl.actual_days} 日）" if hl.actual_days < hl.days else f"近 {hl.days} 個交易日"
        f.put(f"high.{hl.days}", hl.high, "元", base, price_src, note + "最高價")
        f.put(f"low.{hl.days}", hl.low, "元", base, price_src, note + "最低價")
        f.put(f"high.{hl.days}.date", hl.high_date, "日期", base, price_src, note + "最高價發生日")
        f.put(f"low.{hl.days}.date", hl.low_date, "日期", base, price_src, note + "最低價發生日")
    for t in ref["vp_top"]:
        i = t["rank"]
        f.put(f"vp.{i}.low", t["low"], "元", base, price_src, f"近 120 日成交量集中區間第 {i} 名下緣")
        f.put(f"vp.{i}.high", t["high"], "元", base, price_src, f"近 120 日成交量集中區間第 {i} 名上緣")
        f.put(f"vp.{i}.lots", t["lots"], "張", base, price_src, f"近 120 日成交量集中區間第 {i} 名的成交量")

    _chips(f, context)
    _fundamentals(f, context)
    _market(f, context)

    # 沒有產生的固定代號（例如前高前低資料不足、資料集無法取得）一律補上缺值
    for key in static_fact_keys():
        if key not in f.data:
            f.put(key, None, "", None, "", "資料不足或無法取得")
    return {
        "schema_version": SCHEMA_VERSION,
        "code": code,
        "name": name,
        "base_date": base.isoformat(),
        "generated_at": generated_at.isoformat(),
        "report": report_name,
        "facts": dict(sorted(f.data.items())),
    }


def _chips(f: _Facts, ctx: dict) -> None:
    groups = {"foreign": "外資", "trust": "投信", "dealer": "自營商", "total": "合計"}
    inst = ctx["institutional"]
    src = inst["source"]["source"]
    if not inst["source"]["ok"]:
        f.missing([k for k in static_fact_keys() if k.startswith("inst.")], "張", src, _reason(inst["source"]))
    else:
        d = inst["source"]["latest_date"]
        for c in inst["cumulative"]:
            note = f"實際 {c.actual_days} 日" if c.actual_days < c.days else None
            for g, label in groups.items():
                f.put(f"inst.{g}.{c.days}d", c.lots[label], "張", d, src, note)
        for g, label in list(groups.items())[:3]:
            f.put(f"inst.{g}.streak", inst["streaks"][label], "日", d, src, "正為連買、負為連賣")

    m = ctx["margin"]
    src = m["source"]["source"]
    keys = ["margin.balance", "margin.change_5d", "margin.change_20d", "margin.usage", "short.ratio"]
    if not m["source"]["ok"]:
        f.missing(keys, "", src, _reason(m["source"]))
    else:
        d = m["last_date"]
        f.put("margin.balance", m["rows"][0]["margin_balance"], "張", d, src)
        for c in m["changes"]:
            f.put(f"margin.change_{c.days}d", c.margin, "張", d, src)
        f.put("margin.usage", m["usage"], "%", d, src)
        f.put("short.ratio", m["ratio"], "%", d, src, "無融資餘額，不適用" if m["no_margin"] else None)

    fo = ctx["foreign"]
    src = fo["source"]["source"]
    if not fo["source"]["ok"] or not fo.get("holding"):
        f.missing(["foreign.ratio", "foreign.ratio_est"], "%", src, _reason(fo["source"]))
    else:
        h = fo["holding"]
        f.put("foreign.ratio", h.ratio, "%", h.date, src, f"來源公布值；發行股數申報日 {h.declare_date}")
        f.put("foreign.ratio_est", h.estimated_ratio, "%", h.date, src, "推估：" + fo["formula"])

    s = ctx["sbl"]
    src = s["source"]["source"]
    keys = ["sbl.lots", "sbl.change_5d", "sbl.change_20d", "sbl.share_est", "sbl.vs_short"]
    if not s["source"]["ok"] or not s.get("rows"):
        f.missing(keys, "", src, _reason(s["source"]))
    else:
        d = s["source"]["latest_date"]
        f.put("sbl.lots", s["latest_lots"], "張", d, src)
        for c in s["changes"]:
            f.put(f"sbl.change_{c.days}d", c.lots, "張", d, src)
        rel = s["relative"]
        f.put("sbl.share_est", rel.share_of_issued, "%", d, src, "推估：" + s["formula"])
        f.put("sbl.vs_short", rel.vs_short, "倍", d, src, rel.vs_short_note)


def _fundamentals(f: _Facts, ctx: dict) -> None:
    r = ctx["revenue"]
    src = r["source"]["source"]
    keys = ["revenue.latest", "revenue.mom", "revenue.yoy", "revenue.ytd_yoy", "revenue.ttm_yoy"]
    if not r["source"]["ok"] or not r.get("rows"):
        f.missing(keys, "", src, _reason(r["source"]))
    else:
        top = r["rows"][0]
        month = f"{top['year']}-{top['month']:02d}"
        f.put("revenue.latest", top["revenue"] / 1e8, "億元", month, src, "營收所屬月份")
        f.put("revenue.mom", top["mom"], "%", month, src)
        f.put("revenue.yoy", top["yoy"], "%", month, src, None if top["has_last_year"] else "無去年同期資料")
        cum = r.get("cumulative")
        f.put("revenue.ytd_yoy", cum.ytd_yoy if cum else None, "%", month, src)
        f.put("revenue.ttm_yoy", cum.ttm_yoy if cum else None, "%", month, src)

    fin = ctx["financial"]
    src = "FinMind TaiwanStockFinancialStatements、TaiwanStockBalanceSheet、TaiwanStockCashFlowsStatement"
    t = fin["ttm"]
    reasons = fin["reasons"]
    if t is not None:
        p = t.profitability

        def why(*names):
            bad = [n for n in names if reasons[n]]
            return f"無法取得：{reasons[bad[0]]}" if bad else None

        for m, v, unit, need in (
            ("gross_margin", p.gross_margin, "%", ("損益表",)), ("operating_margin", p.operating_margin, "%", ("損益表",)),
            ("net_margin", p.net_margin, "%", ("損益表",)), ("roe", p.roe, "%", ("損益表", "資產負債表")),
            ("roa", p.roa, "%", ("損益表", "資產負債表")),
            ("ocf", _yi(t.ocf), "億元", ("現金流量表",)), ("capex", _yi(t.capex), "億元", ("現金流量表",)),
            ("fcf", _yi(t.fcf), "億元", ("現金流量表",)),
            ("ocf_to_ni", t.ocf_to_net_income, "倍", ("現金流量表", "損益表")),
        ):
            note = why(*need) if v is None else None
            if m == "ocf_to_ni" and t.ocf_to_net_income_note:
                note = t.ocf_to_net_income_note
            f.put(f"fin.ttm.{m}", v, unit, t.end_date, src, note or ("近 4 季" if v is not None else None))
    if fin["quarters"]:
        q = fin["quarters"][0]
        s = q.structure
        note = f"無法取得：{reasons['資產負債表']}" if reasons["資產負債表"] else None
        f.put("fin.debt_ratio", s.debt_ratio, "%", q.date, src, note)
        f.put("fin.current_ratio", s.current_ratio, "%", q.date, src, note)
        f.put("fin.cash_to_assets", s.cash_to_assets, "%", q.date, src, note)

    v = ctx["valuation"]
    src = v["source"]["source"]
    names = {"本益比": "per", "股價淨值比": "pbr", "殖利率": "yield"}
    if not v["source"]["ok"] or not v.get("rows"):
        f.missing([k for k in static_fact_keys() if k.startswith("val.")], "", src, _reason(v["source"]))
    else:
        for label, stats, unit in v["rows"]:
            key = names[label]
            u = "%" if key == "yield" else "倍"
            st3 = stats["3y"]
            f.put(f"val.{key}", st3.latest, u, st3.latest_date, src, "來源數值，不重算")
            for wkey, st in stats.items():
                f.put(f"val.{key}.min_{wkey}", st.minimum, u, st.latest_date, src)
                f.put(f"val.{key}.median_{wkey}", st.median, u, st.latest_date, src)
                f.put(f"val.{key}.max_{wkey}", st.maximum, u, st.latest_date, src)
                f.put(f"val.{key}.pct_{wkey}", st.percentile, "%", st.latest_date, src, "區間內小於或等於最新值的交易日比例")

    dv = ctx["dividend"]
    src = dv["source"]["source"]
    if not dv["source"]["ok"] or not dv.get("rows"):
        f.missing(["div.latest.year", "div.latest.cash", "div.latest.stock"], "", src, _reason(dv["source"]))
    else:
        y, d = dv["rows"][0], dv["source"]["latest_date"]
        f.put("div.latest.year", y.year, "年", d, src, "股利所屬年度")
        f.put("div.latest.cash", y.cash, "元", d, src, f"{y.year} 年度現金股利合計")
        f.put("div.latest.stock", y.stock, "元", d, src, f"{y.year} 年度股票股利合計")


def _yi(v: Any) -> Any:
    if v is NOT_APPLICABLE:
        return v
    x = to_float(v)
    return None if x is None else x / 1e8


def _market(f: _Facts, ctx: dict) -> None:
    mk = ctx["market"]
    src = "臺灣證券交易所 MI_5MINS_HIST、MI_INDEX；個股日成交"
    keys = [k for k in static_fact_keys() if k.startswith("mkt.")]
    if not mk.get("available"):
        f.missing(keys, "%", src, f"無法取得：{mk.get('reason')}")
    else:
        for r in mk["rows"]:
            note = "；".join(r.notes) or None
            for s, v in (("stock", r.stock), ("market", r.market), ("sector", r.sector),
                         ("vs_market", r.vs_market), ("vs_sector", r.vs_sector)):
                unit = "百分點" if s.startswith("vs_") else "%"
                n = note
                if s in ("sector", "vs_sector") and not mk["sector_name"]:
                    n = mk["no_sector_note"]
                f.put(f"mkt.{s}.{r.days}d", v, unit, ctx["base_date"], src, n)

    pe = ctx["peers"]
    if not pe.get("available"):
        return
    for row in pe["rows"]:
        quarter = row.ttm_end
        for m in PEER_METRICS:
            value = getattr(row, m)
            if m == "market_cap":
                value, unit, as_of = _yi(value), "億元", pe["closes_date"]
            elif m in ("per", "pbr"):
                unit, as_of = "倍", row.per_date
            elif m == "revenue_yoy":
                unit = "%"
                as_of = f"{row.revenue_month[0]}-{row.revenue_month[1]:02d}" if row.revenue_month else None
            else:
                unit, as_of = "%", quarter
            note = None
            if m in row.unavailable:
                note = f"無法取得：{row.unavailable[m]}"
            elif m in row.missing:
                note = row.missing[m]
            elif m == "market_cap":
                note = "推估"
            f.put(f"peer.{row.code}.{m}", value, unit, as_of, "同業比較（STOCK_DAY_ALL、FinMind）", note)


# ---- 篩選 ----

SCREEN_CODE = "screen"
SCREEN_SOURCE = "全市場篩選（證交所 BWIBBU_ALL、t187ap06_L_ci、MI_INDEX；FinMind）"


def build_screen_facts(context: dict, report_name: str, generated_at: datetime) -> dict:
    """篩選的 facts.json：每家評分候選股的 s.<代號>.<m>、漏斗家數 funnel.<step>、實際使用的設定 config。代號見 openspec/specs/screen-report/spec.md。"""
    f = _Facts()
    base, val_date = context["base_date"], context["valuation_date"]
    val_src = "臺灣證券交易所 BWIBBU_ALL"
    per_src = "FinMind TaiwanStockPER"
    fin_src = "FinMind TaiwanStockFinancialStatements、TaiwanStockBalanceSheet、TaiwanStockCashFlowsStatement"
    for r in context["top"] + context["rest"]:
        k = f"s.{r['code']}"
        f.put(f"{k}.rank", r["rank"], "名", base, SCREEN_SOURCE, "暫定" if context["tentative"] else None)
        for m in ("score", "score_val", "score_quality", "score_trend"):
            note = "依篩選公式計算"
            if m == "score" and r["capped"]:
                note = f"趨勢分數 {r['score_trend']:.2f} 低於 {context['trend_floor']:g}，總分上限 {r['cap']:.2f}"
            if m == "score_quality" and r["roe_years_note"]:  # 與卡片相同：年度不齊全時一律標註，不論是否壓低
                note = r["roe_years_note"]
            f.put(f"{k}.{m}", r[m], "分", base, SCREEN_SOURCE, note)
        f.put(f"{k}.score_raw", r["score_raw"], "分", base, SCREEN_SOURCE, "價值陷阱上限前的總分")
        f.put(f"{k}.rel_val", r["rel_val"], "倍", val_date, val_src, "max(本益比 ÷ 中位數, 股價淨值比 ÷ 中位數)")
        f.put(f"{k}.rel_val_avg", r["rel_val_avg"], "倍", val_date, val_src, "(本益比 ÷ 中位數 + 股價淨值比 ÷ 中位數) ÷ 2")
        for m in ("per", "pbr", "per_median", "pbr_median"):
            f.put(f"{k}.{m}", r[m], "倍", val_date, val_src, "產業別或全市場中位數" if m.endswith("median") else None)
        for m in ("per_pct_10y", "pbr_pct_10y"):
            f.put(f"{k}.{m}", r[m], "%", r["per_date"], per_src, "近 10 年區間內小於或等於最新值的交易日比例")
        for m, unit in (("roe", "%"), ("gross_margin", "%"), ("operating_margin", "%"), ("opex_ratio", "%"), ("ocf_to_profit", "倍"),
                        ("gm_change", "百分點"), ("opex_change", "百分點"), ("roe_change", "百分點")):
            note = "與前一年同期的近 4 季相比" if m.endswith("_change") else "近 4 季"
            if m == "ocf_to_profit":
                note = "近 4 季營業現金流 ÷ max(營業利益, 稅後淨利)"
            f.put(f"{k}.{m}", r[m], unit, r["quarter_end"], fin_src, note)
        years = f"近 3 個完整年度採用 {r['roe_years_used']} 年"
        f.put(f"{k}.roe_3y_avg", r["roe_3y_avg"], "%", r["quarter_end"], fin_src,
              f"{years}；沒有完整年度" if r["roe_3y_avg"] is None else f"{years}的 ROE 平均")
        f.put(f"{k}.roe_quality", r["roe_quality"], "%", r["quarter_end"], fin_src,
              "沒有完整年度，只用近 4 季" if r["roe_3y_avg"] is None else "近 4 季與近 3 個完整年度平均取較低值")
        f.put(f"{k}.roe_gap", r["roe_gap"], "百分點", r["quarter_end"], fin_src, "近 4 季 ROE − 近 3 個完整年度 ROE 平均")
        f.put(f"{k}.risk_level", r["risk_level"], "文字", base, SCREEN_SOURCE, r["risk_reason"])
        f.put(f"{k}.fcf", _yi(r["fcf"]), "億元", r["quarter_end"], fin_src, "近 4 季自由現金流")
        f.put(f"{k}.debt_ratio", r["debt_ratio"], "%", r["quarter_end"], fin_src, "最新一季負債比率")
        f.put(f"{k}.ni_to_oi", r["ni_to_oi"], "倍", r["quarter_end"], fin_src, "近 4 季稅後淨利 ÷ 營業利益")
        f.put(f"{k}.flags", r["flag_names"], "文字", base, SCREEN_SOURCE, "成立的風險標記，不影響分數與排名")
        month = f"{r['revenue_month'][0]}-{r['revenue_month'][1]:02d}" if r["revenue_month"] else None
        f.put(f"{k}.revenue_3m_yoy", r["revenue_3m_yoy"], "%", month, "FinMind TaiwanStockMonthRevenue", "近 3 個月合計")
        f.put(f"{k}.turnover_median20", r["turnover_median20"], "萬元", base, "臺灣證券交易所 MI_INDEX",
              f"近 {context['turnover_days']} 個交易日成交金額中位數")
        f.put(f"{k}.close", r["close"], "元", r["close_date"], "臺灣證券交易所 MI_INDEX",
              "收盤價，未還原除權息" + ("；篩選基準日無成交，用最近一個收盤價" if r["close_date"] and r["close_date"] != base else ""))
        f.put(f"{k}.dividend_yield", r["dividend_yield"], "%", val_date, val_src, "證交所提供的殖利率")
    for key, label, n in context["funnel"]:
        f.put(f"funnel.{key}", n, "家", base, SCREEN_SOURCE, label)
    return {
        "schema_version": SCREEN_SCHEMA_VERSION,
        "code": SCREEN_CODE,
        "name": context["title"],
        "base_date": base.isoformat(),
        "generated_at": generated_at.isoformat(),
        "report": report_name,
        "top": [{"code": r["code"], "name": r["name"]} for r in context["top"]],
        "config": context["config"],
        "facts": dict(sorted(f.data.items())),
    }


# ---- 序列化與雜湊 ----


def dumps(facts: dict) -> str:
    """固定格式序列化：雜湊以這個字串計算。"""
    return json.dumps(facts, ensure_ascii=False, sort_keys=True, indent=1)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
