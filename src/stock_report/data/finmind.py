"""FinMind 免費方案資料（一律帶 data_id）。"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import httpx
import pandas as pd

from stock_report.data.cache import FileCache, Policy, permanent, update_at
from stock_report.data.http import RequestFailedError, send
from stock_report.data.models import DatasetResult, DatasetStatus, SourceMeta
from stock_report.data.throttle import Throttle
from stock_report.dates import shift_month, years_before

API_URL = "https://api.finmindtrade.com/api/v4/data"

INSTITUTIONAL = "TaiwanStockInstitutionalInvestorsBuySell"
MARGIN = "TaiwanStockMarginPurchaseShortSale"
REVENUE = "TaiwanStockMonthRevenue"
PER = "TaiwanStockPER"
DIVIDEND = "TaiwanStockDividend"
INCOME = "TaiwanStockFinancialStatements"
BALANCE = "TaiwanStockBalanceSheet"
CASH_FLOW = "TaiwanStockCashFlowsStatement"
SHAREHOLDING = "TaiwanStockShareholding"
SHORT_SALE = "TaiwanDailyShortSaleBalances"

# 財報各表取用的 type（見 openspec/specs/financial-statements/spec.md）；其餘科目不使用
STATEMENT_TYPES = {
    INCOME: (
        "Revenue", "GrossProfit", "OperatingIncome", "IncomeAfterTaxes", "IncomeAfterTax",
        "EquityAttributableToOwnersOfParent", "EPS",
    ),
    BALANCE: (
        "TotalAssets", "Liabilities", "CurrentAssets", "CurrentLiabilities", "CashAndCashEquivalents",
        "Inventories", "AccountsReceivableNet", "EquityAttributableToOwnersOfParent",
    ),
    CASH_FLOW: ("CashFlowsFromOperatingActivities", "PropertyAndPlantAndEquipment", "CashBalancesEndOfPeriod"),
}


@dataclass(frozen=True)
class DatasetSpec:
    dataset: str
    label: str
    policy: Policy


SPECS = {
    INSTITUTIONAL: DatasetSpec(INSTITUTIONAL, "三大法人買賣超", update_at(20)),
    MARGIN: DatasetSpec(MARGIN, "融資融券", update_at(21)),
    PER: DatasetSpec(PER, "本益比／淨值比／殖利率", update_at(18)),
    REVENUE: DatasetSpec(REVENUE, "月營收", update_at(0, weekdays_only=False)),
    DIVIDEND: DatasetSpec(DIVIDEND, "股利政策", update_at(0, weekdays_only=False)),
    # 延伸資料集排在既有資料集之後請求：額度若中途用完，既有區塊先拿到資料
    INCOME: DatasetSpec(INCOME, "損益表", update_at(0, weekdays_only=False)),
    BALANCE: DatasetSpec(BALANCE, "資產負債表", update_at(0, weekdays_only=False)),
    CASH_FLOW: DatasetSpec(CASH_FLOW, "現金流量表", update_at(0, weekdays_only=False)),
    SHAREHOLDING: DatasetSpec(SHAREHOLDING, "外資持股", update_at(21)),
    SHORT_SALE: DatasetSpec(SHORT_SALE, "融券與借券賣出餘額", update_at(21)),
}


def classify(resp: httpx.Response) -> tuple[DatasetStatus, str | None, Any]:
    """依 HTTP 狀態碼與 `msg` 分類；無法歸類的一律為其他錯誤並保留原始訊息。回傳 (狀態, 訊息, 解析後的 body)。"""
    try:
        body = resp.json()
    except ValueError:
        return DatasetStatus.UNAVAILABLE_ERROR, f"HTTP {resp.status_code}，回應不是 JSON", None
    msg = str(body.get("msg", "")) if isinstance(body, dict) else ""
    if resp.status_code == 200 and isinstance(body, dict) and body.get("status") == 200:
        return DatasetStatus.OK, None, body
    if resp.status_code == 400 and msg.startswith("Your level is"):
        return DatasetStatus.UNAVAILABLE_PERMISSION, msg, body
    if resp.status_code == 402 or "upper limit" in msg:
        return DatasetStatus.UNAVAILABLE_QUOTA, msg, body
    return DatasetStatus.UNAVAILABLE_ERROR, msg or f"HTTP {resp.status_code}", body


def _months_ago(d: date, months: int) -> date:
    y, m = shift_month(d.year, d.month, -months)
    return date(y, m, 1)


def periods(today: date) -> dict[str, date]:
    """各資料集的 start_date。以今天往回推，讓同日重跑能命中快取。"""
    return {
        INSTITUTIONAL: today - timedelta(days=120),
        MARGIN: today - timedelta(days=120),
        PER: years_before(today, 10),  # 近 3 年統計從同一份資料篩選
        REVENUE: _months_ago(today, 37),  # date 欄位為營收月份的次月，多抓一個月才有完整 36 個營收月份
        DIVIDEND: date(today.year - 11, 1, 1),
        # 涵蓋最近 10 個完整年度，以及第一年平均值所需的前一年年底
        INCOME: date(today.year - 11, 1, 1),
        BALANCE: date(today.year - 11, 1, 1),
        CASH_FLOW: date(today.year - 11, 1, 1),
        SHAREHOLDING: today - timedelta(days=120),
        SHORT_SALE: today - timedelta(days=120),
    }


# 同業只取比較項目所需的資料；不取現金流量表
PEER_DATASETS = (INCOME, BALANCE, PER, REVENUE)


def peer_periods(today: date) -> dict[str, date]:
    """同業各資料集的 start_date：近 4 季與 ROE 期初權益、最新本益比、最新月營收年增率。"""
    return {
        INCOME: date(today.year - 2, 1, 1),
        BALANCE: date(today.year - 2, 1, 1),
        PER: today - timedelta(days=30),
        REVENUE: _months_ago(today, 15),  # date 欄位為營收月份的次月
    }


class FinMindClient:
    def __init__(
        self,
        http: httpx.Client,
        cache: FileCache,
        throttle: Throttle,
        token: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.http = http
        self.cache = cache
        self.throttle = throttle
        self.token = token
        self.sleep = sleep
        self.quota_exhausted = False

    @property
    def anonymous(self) -> bool:
        return self.token is None

    def fetch(self, dataset: str, code: str, start: date, end: date) -> DatasetResult:
        spec = SPECS[dataset]
        source = f"FinMind {dataset}"
        params = {"dataset": dataset, "data_id": code, "start_date": start.isoformat(), "end_date": end.isoformat()}

        # 快取鍵只用代號；查詢日期每天都會變，鍵裡若含日期，隔天就一定查不到仍有效的快取
        hit = self.cache.get("finmind", dataset, code, spec.policy)
        if hit is not None and str(hit.params.get("start_date", "9999")) <= params["start_date"]:
            return self._result(spec, hit.payload, hit.fetched_at, start, from_cache=True)

        if self.quota_exhausted:
            return DatasetResult.unavailable(spec.label, DatasetStatus.UNAVAILABLE_QUOTA, source, "本次執行先前已達 FinMind 請求上限")

        headers = {"Authorization": f"Bearer {self.token}"} if self.token else None
        try:
            resp = send(self.http, self.throttle, API_URL, params, headers, sleep=self.sleep)
        except RequestFailedError as exc:
            # 只有連線失敗、逾時、5xx 才退回過期快取；權限不足與額度用完照實標示
            old = self.cache.get("finmind", dataset, code, permanent())
            if old is not None and str(old.params.get("start_date", "9999")) <= params["start_date"]:
                result = self._result(spec, old.payload, old.fetched_at, start, from_cache=True)
                if result.ok:
                    result.meta.stale_reason = str(exc)
                    return result
            return DatasetResult.unavailable(spec.label, DatasetStatus.UNAVAILABLE_ERROR, source, str(exc))

        status, msg, body = classify(resp)
        if status is DatasetStatus.UNAVAILABLE_QUOTA:
            self.quota_exhausted = True
        if status is not DatasetStatus.OK:
            return DatasetResult.unavailable(spec.label, status, source, msg)
        if not body.get("data"):
            return DatasetResult.unavailable(spec.label, DatasetStatus.UNAVAILABLE_ERROR, source, "查無資料")

        result = self._result(spec, body, None, start, from_cache=False)
        if result.ok:  # 格式異常的回應不寫入快取
            result.meta.fetched_at = self.cache.put("finmind", dataset, code, params, body).fetched_at
        return result

    def _result(
        self, spec: DatasetSpec, payload: Any, fetched_at: datetime | None, start: date, from_cache: bool
    ) -> DatasetResult:
        source = f"FinMind {spec.dataset}"
        try:
            frame = NORMALIZERS[spec.dataset](payload.get("data") or [])
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            return DatasetResult.unavailable(spec.label, DatasetStatus.UNAVAILABLE_ERROR, source, f"資料格式異常：{exc}")
        if not frame.empty:
            # 只排除早於起始日的列；日期空白的列保留（例如股利依所屬年度彙總，不靠這個日期）
            frame = frame[frame["date"].map(lambda d: d is None or d >= start)].reset_index(drop=True)
        dates = frame["date"].dropna() if not frame.empty else pd.Series(dtype=object)
        meta = SourceMeta(
            source=source,
            start_date=min(dates) if len(dates) else None,
            end_date=max(dates) if len(dates) else None,
            latest_date=max(dates) if len(dates) else None,
            fetched_at=fetched_at,
            from_cache=from_cache,
        )
        return DatasetResult(spec.label, DatasetStatus.OK, meta, frame)

    def fetch_peer(self, code: str, today: date) -> dict[str, DatasetResult]:
        starts = peer_periods(today)
        return {ds: self.fetch(ds, code, starts[ds], today) for ds in PEER_DATASETS}

    def fetch_all(self, code: str, today: date) -> dict[str, DatasetResult]:
        starts = periods(today)
        return {ds: self.fetch(ds, code, starts[ds], today) for ds in SPECS}


# ---- 正規化 ----


def _to_date(s: Any) -> date | None:
    """空字串、None、NaN 為缺值；其他無法解析的字串拋出 ValueError（訊息含原文）。"""
    if not isinstance(s, str):
        if s is None or pd.isna(s):
            return None
        raise ValueError(f"無法解析的日期：{s!r}")
    s = s.strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError as exc:
        raise ValueError(f"無法解析的日期：{s!r}") from exc


def _institutional(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=["date", "name", "buy", "sell"])
    frame["date"] = frame["date"].map(_to_date)
    frame[["buy", "sell"]] = frame[["buy", "sell"]].astype("Int64")
    return frame


_MARGIN_COLUMNS = {
    "MarginPurchaseTodayBalance": "margin_balance",
    "MarginPurchaseLimit": "margin_limit",
    "ShortSaleTodayBalance": "short_balance",
}


def _margin(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=["date", *_MARGIN_COLUMNS]).rename(columns=_MARGIN_COLUMNS)
    frame["date"] = frame["date"].map(_to_date)
    for col in _MARGIN_COLUMNS.values():
        frame[col] = frame[col].astype("Int64")
    return frame.sort_values("date").reset_index(drop=True)


def _revenue(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=["date", "revenue_year", "revenue_month", "revenue"])
    frame["date"] = frame["date"].map(_to_date)
    frame[["revenue_year", "revenue_month", "revenue"]] = frame[["revenue_year", "revenue_month", "revenue"]].astype("Int64")
    return frame


def _per(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=["date", "PER", "PBR", "dividend_yield"])
    frame["date"] = frame["date"].map(_to_date)
    frame[["PER", "PBR", "dividend_yield"]] = frame[["PER", "PBR", "dividend_yield"]].astype("Float64")
    return frame.sort_values("date").reset_index(drop=True)


_DIVIDEND_COLUMNS = [
    "date", "year", "CashEarningsDistribution", "CashStatutorySurplus", "StockEarningsDistribution",
    "StockStatutorySurplus", "CashExDividendTradingDate", "StockExDividendTradingDate",
]


def _dividend(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=_DIVIDEND_COLUMNS)
    for col in ("date", "CashExDividendTradingDate", "StockExDividendTradingDate"):
        frame[col] = frame[col].map(_to_date)
    return frame


def _statement(dataset: str) -> Callable[[list[dict]], pd.DataFrame]:
    """財報長表轉寬表：一季一列、一科目一欄。只取 STATEMENT_TYPES 列出的科目，重複的 (date, type) 取最後一筆。"""
    types = STATEMENT_TYPES[dataset]

    def normalize(rows: list[dict]) -> pd.DataFrame:
        df = pd.DataFrame(rows, columns=["date", "type", "value"])
        df = df[df["type"].isin(types)].copy()
        df["date"] = df["date"].map(_to_date)
        df["value"] = df["value"].astype("float64")
        wide = (
            df.drop_duplicates(["date", "type"], keep="last")
            .pivot(index="date", columns="type", values="value")
            .reindex(columns=list(types))
        )
        if dataset == INCOME:
            # 稅後淨利：IncomeAfterTaxes，沒有時改用 IncomeAfterTax（例如金融業）
            wide["NetIncome"] = wide["IncomeAfterTaxes"].combine_first(wide["IncomeAfterTax"])
            wide = wide.drop(columns=["IncomeAfterTaxes", "IncomeAfterTax"])
        wide.columns.name = None
        return wide.sort_index().reset_index()

    return normalize


_SHAREHOLDING_COLUMNS = ["date", "ForeignInvestmentShares", "ForeignInvestmentSharesRatio", "NumberOfSharesIssued", "RecentlyDeclareDate"]


def _shareholding(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=_SHAREHOLDING_COLUMNS)
    for col in ("date", "RecentlyDeclareDate"):
        frame[col] = frame[col].map(_to_date)
    frame[["ForeignInvestmentShares", "NumberOfSharesIssued"]] = frame[["ForeignInvestmentShares", "NumberOfSharesIssued"]].astype("Int64")
    frame["ForeignInvestmentSharesRatio"] = frame["ForeignInvestmentSharesRatio"].astype("Float64")
    return frame.sort_values("date").reset_index(drop=True)


_SHORT_SALE_COLUMNS = {
    "SBLShortSalesCurrentDayBalance": "sbl_balance",  # 借券賣出餘額（股）
    "MarginShortSalesCurrentDayBalance": "short_balance",  # 融券餘額（股）
}


def _short_sale(rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=["date", *_SHORT_SALE_COLUMNS]).rename(columns=_SHORT_SALE_COLUMNS)
    frame["date"] = frame["date"].map(_to_date)
    for col in _SHORT_SALE_COLUMNS.values():
        frame[col] = frame[col].astype("Int64")
    return frame.sort_values("date").reset_index(drop=True)


NORMALIZERS: dict[str, Callable[[list[dict]], pd.DataFrame]] = {
    INSTITUTIONAL: _institutional,
    MARGIN: _margin,
    REVENUE: _revenue,
    PER: _per,
    DIVIDEND: _dividend,
    INCOME: _statement(INCOME),
    BALANCE: _statement(BALANCE),
    CASH_FLOW: _statement(CASH_FLOW),
    SHAREHOLDING: _shareholding,
    SHORT_SALE: _short_sale,
}
