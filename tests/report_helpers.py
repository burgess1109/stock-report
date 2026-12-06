"""報告測試用的輸入：固定的日成交與 FinMind fixture。"""

from __future__ import annotations

import tempfile
from datetime import date, datetime, timedelta

import pandas as pd

from finmind_helpers import FakeFinMind, make_client
from stock_report.config import TAIPEI
from stock_report.data.models import DatasetResult, DatasetStatus, SourceMeta
from stock_report.data.twse import ListedCompany
from stock_report.report.builder import ReportInput
from test_technical import load_prices

NOW = datetime(2026, 12, 4, 22, 0, tzinfo=TAIPEI)
COMPANY = ListedCompany("2330", "台積電", "半導體業", date(1994, 9, 5), date(2026, 12, 3), "24", 25_932_364_970)
NANYA = ListedCompany("2408", "南亞科", "半導體業", date(2000, 8, 17), date(2026, 12, 4), "24", 3_450_205_894)
FUBON = ListedCompany("2881", "富邦金", "金融保險業", date(2001, 12, 19), date(2026, 12, 4), "17", 14_007_364_952)


def sample_prices() -> pd.DataFrame:
    """把 prices_sample.csv 重新排到以 2026-12-04 結尾的連續平日，讓法人資料能對上收盤價。"""
    df = load_prices()
    days, d = [], date(2026, 12, 4)
    while len(days) < len(df):
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    df["date"] = days[::-1]
    df["has_note"] = df["note"] != ""
    df["volume"] = df["volume"].astype("Int64")
    return df


def price_result(frame: pd.DataFrame | None = None) -> DatasetResult:
    frame = sample_prices() if frame is None else frame
    meta = SourceMeta(
        "臺灣證券交易所 STOCK_DAY", frame["date"].iloc[0], frame["date"].iloc[-1], frame["date"].iloc[-1], NOW, False
    )
    return DatasetResult("個股日成交", DatasetStatus.OK, meta, frame)


def finmind_results(fake: FakeFinMind | None = None, code: str = "2330") -> dict[str, DatasetResult]:
    """沒有該代號 fixture 的資料集，FakeFinMind 會退回 2330／2408 的 fixture。"""
    fake = fake or FakeFinMind()
    with tempfile.TemporaryDirectory() as tmp:
        return make_client(tmp, fake, now=NOW).fetch_all(code, NOW.date())


def market_data(company: ListedCompany, prices: DatasetResult, fake_twse=None, fake_finmind=None):
    """以錄製的指數、全市場收盤行情（產業別 24、17）與 FinMind fixture，走 CLI 相同的流程組出市場資料。"""
    from stock_report.cli import _market_data
    from twse_helpers import FakeTwse, load_fixture, make_client as make_twse

    fake_twse = fake_twse or FakeTwse()
    fake_twse.listing = load_fixture("listing_24_17.json")
    with tempfile.TemporaryDirectory() as tmp:
        twse, _, _ = make_twse(tmp, fake_twse, NOW)
        twse.listing()
        finmind = make_client(tmp, fake_finmind or FakeFinMind(), now=NOW)
        return _market_data(twse, finmind, company, prices, NOW.date())


def sample_input(
    fake: FakeFinMind | None = None,
    prices: pd.DataFrame | None = None,
    company: ListedCompany = COMPANY,
    market: bool = True,
) -> ReportInput:
    price = price_result(prices)
    return ReportInput(
        company.code, company, price, finmind_results(fake, company.code), NOW,
        market=market_data(company, price) if market else None,
    )
