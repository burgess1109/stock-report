"""同業比較。規則見 openspec/specs/peer-comparison/spec.md。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd

from stock_report.data import finmind as fm
from stock_report.data.models import DatasetResult
from stock_report.data.twse import ListedCompany
from stock_report.metrics import financial_statements, fundamentals
from stock_report.numbers import to_float

PEER_COUNT = 5
MARKET_CAP_FORMULA = "推估市值 = 證交所全市場當日收盤行情的收盤價 × 上市公司清單的已發行普通股數"
PEER_NOTE = "同業依證交所官方產業別歸類，同一產業別內的公司業務不一定相近"


@dataclass
class Candidate:
    code: str
    name: str
    close: float | None
    shares: int | None

    @property
    def market_cap(self) -> float | None:
        if self.close is None or not self.shares:
            return None
        return self.close * self.shares


@dataclass
class Candidates:
    ranked: list[Candidate]  # 有推估市值者，依市值由大到小、代號由小到大
    no_close: int  # 當日無收盤價而未列入排名的家數
    no_shares: int  # 已發行普通股數缺值而未列入排名的家數


def candidates(listing: dict[str, ListedCompany], closes: pd.DataFrame, code: str, industry_code: str) -> Candidates:
    """同一產業別的其他上市公司，依推估市值排序；無收盤價或無股數者不參與排名。"""
    close_of = {c: to_float(v) for c, v in zip(closes["code"], closes["close"])}
    ranked, no_close, no_shares = [], 0, 0
    for comp in listing.values():
        if comp.industry_code != industry_code or comp.code == code:
            continue
        cand = Candidate(comp.code, comp.name, close_of.get(comp.code), comp.shares_issued)
        if cand.close is None:
            no_close += 1
        elif not cand.shares:
            no_shares += 1
        else:
            ranked.append(cand)
    ranked.sort(key=lambda c: (-c.market_cap, c.code))
    return Candidates(ranked, no_close, no_shares)


def select(cands: Candidates, n: int = PEER_COUNT) -> list[Candidate]:
    return cands.ranked[:n]


def self_candidate(company: ListedCompany, closes: pd.DataFrame) -> Candidate:
    match = closes[closes["code"] == company.code]["close"]
    return Candidate(company.code, company.name, to_float(match.iloc[0]) if len(match) else None, company.shares_issued)


@dataclass
class PeerRow:
    code: str
    name: str
    is_self: bool
    market_cap: float | None
    gross_margin: Any = None
    operating_margin: Any = None
    roe: float | None = None
    ttm_end: date | None = None  # 近 4 季的最新季度
    per: float | None = None
    pbr: float | None = None
    per_date: date | None = None
    revenue_yoy: float | None = None
    revenue_month: tuple[int, int] | None = None
    # 項目 → 無法取得的原因（資料集無法取得時）
    unavailable: dict[str, str] = field(default_factory=dict)
    # 項目 → 資料有取得但算不出來的原因（例如財報不足 4 季）
    missing: dict[str, str] = field(default_factory=dict)


def _reason(result: DatasetResult | None) -> str | None:
    if result is None:
        return "未取得"
    if not result.ok or result.frame.empty:
        return result.reason or "查無資料"
    return None


def peer_row(cand: Candidate, results: dict[str, DatasetResult], is_financial: bool, is_self: bool = False) -> PeerRow:
    """一家公司的比較項目；本股與同業共用同一套公式。"""
    row = PeerRow(cand.code, cand.name, is_self, cand.market_cap)
    income, balance = results.get(fm.INCOME), results.get(fm.BALANCE)
    inc_reason, bal_reason = _reason(income), _reason(balance)
    if inc_reason:
        for item in ("gross_margin", "operating_margin", "roe"):
            row.unavailable[item] = inc_reason
    else:
        q = financial_statements.quarterly(income.frame, None if bal_reason else balance.frame, None)
        t = financial_statements.ttm(q, is_financial)
        if t is not None:
            row.gross_margin = t.profitability.gross_margin
            row.operating_margin = t.profitability.operating_margin
            row.roe = t.profitability.roe
            row.ttm_end = t.end_date
        for item in ("gross_margin", "operating_margin", "roe"):
            if getattr(row, item) is None and item not in row.unavailable:
                row.missing[item] = "財報資料不足"
        if bal_reason:
            row.unavailable["roe"] = bal_reason
    per = results.get(fm.PER)
    if (r := _reason(per)) is not None:
        row.unavailable["per"] = row.unavailable["pbr"] = r
    else:
        last = per.frame.sort_values("date").iloc[-1]
        row.per, row.pbr, row.per_date = to_float(last["PER"]), to_float(last["PBR"]), last["date"]
        for item in ("per", "pbr"):
            if getattr(row, item) is None:
                row.missing[item] = "來源無數值"
    rev = results.get(fm.REVENUE)
    if (r := _reason(rev)) is not None:
        row.unavailable["revenue_yoy"] = r
    else:
        table = fundamentals.revenue_table(rev.frame)
        if table.empty:
            row.missing["revenue_yoy"] = "查無營收資料"
        else:
            latest = table.iloc[0]
            row.revenue_yoy = to_float(latest["yoy"])
            row.revenue_month = (int(latest["year"]), int(latest["month"]))
            if row.revenue_yoy is None:
                row.missing["revenue_yoy"] = "無去年同期資料"
    return row
