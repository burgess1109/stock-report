"""命令列入口。

結束碼：0 成功；1 必要資料無法取得或其他錯誤；2 命令列參數錯誤（argparse）；3 代號不支援。
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import httpx

from stock_report.config import DEFAULT_CACHE_DIR, DEFAULT_REPORT_DIR, HTTP_TIMEOUT, TAIPEI, finmind_token
from stock_report.data.cache import FileCache
from stock_report.data.finmind import FinMindClient
from stock_report.data.http import RequestFailedError
from stock_report.data.models import DatasetResult
from stock_report.data.throttle import Throttle
from stock_report.data.twse import (
    ListedCompany,
    StockDayUnavailableError,
    TwseBlockedError,
    TwseClient,
    TwseFormatError,
    UnsupportedCodeError,
)
from stock_report.metrics import market_context, peers
from stock_report.report.builder import (
    MarketData,
    PeerData,
    ReportInput,
    build_context,
    render,
    report_base_date,
    sector_status,
)

EXIT_OK, EXIT_ERROR, EXIT_UNSUPPORTED = 0, 1, 3
USER_AGENT = "stock-report/0.1"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="stock-report", description="輸入上市股票代號，產生個股分析報告（HTML）")
    parser.add_argument("code", help="上市股票代號，例如 2330")
    parser.add_argument("--output", type=Path, help="報告輸出路徑（預設 reports/<代號>_<基準日>.html）")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR, help="快取目錄（預設 .cache/）")
    parser.add_argument("--debug", action="store_true", help="輸出每次對外請求的時間戳記")
    return parser


def _err(msg: str) -> None:
    print(f"錯誤：{msg}", file=sys.stderr)


def main(
    argv: list[str] | None = None,
    http: httpx.Client | None = None,
    now: Callable[[], datetime] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    args = build_parser().parse_args(argv)
    if args.debug:
        logging.basicConfig(level=logging.DEBUG, format="%(asctime)s.%(msecs)03d %(name)s %(message)s", datefmt="%H:%M:%S")
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
    else:
        logging.basicConfig(level=logging.WARNING, format="%(message)s")

    now = now or (lambda: datetime.now(TAIPEI))
    owns_http = http is None
    if owns_http:
        http = httpx.Client(timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    try:
        return _run(args, http, now, sleep)
    except Exception as exc:  # 未預期的錯誤：只輸出一行訊息，不印 stack trace
        _err(f"未預期的錯誤：{type(exc).__name__}: {exc}")
        logging.getLogger(__name__).debug("未預期的錯誤", exc_info=True)
        return EXIT_ERROR
    finally:
        if owns_http:
            http.close()


def _run(args: argparse.Namespace, http: httpx.Client, now: Callable[[], datetime], sleep: Callable[[float], None]) -> int:
    cache = FileCache(args.cache_dir, now=now)
    throttle = Throttle(sleep=sleep)
    twse = TwseClient(http, cache, throttle, sleep=sleep)
    token = finmind_token()
    finmind = FinMindClient(http, cache, throttle, token, sleep=sleep)
    code = args.code.strip()
    started = now()

    try:
        company = twse.company(code)
    except UnsupportedCodeError as exc:
        _err(str(exc))
        return EXIT_UNSUPPORTED
    except (RequestFailedError, TwseBlockedError, TwseFormatError) as exc:
        _err(f"上市公司清單無法取得：{exc}")
        return EXIT_ERROR

    if finmind.anonymous:
        print("提示：未設定 FINMIND_TOKEN（.env 或環境變數），目前以匿名身分使用 FinMind 額度（每小時 300 次）。")

    try:
        prices = twse.stock_day(code, started.date(), company.listed_date)
    except StockDayUnavailableError as exc:
        _err(str(exc))
        return EXIT_ERROR

    results = finmind.fetch_all(code, started.date())
    market = _market_data(twse, finmind, company, prices, started.date())
    inp = ReportInput(code, company, prices, results, started, listing_status=twse.listing_status, market=market)
    context = build_context(inp)
    html = render(context)

    output = args.output or DEFAULT_REPORT_DIR / f"{code}_{context['base_date']}.html"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")

    print(f"{code} {company.name}，報告基準日 {context['base_date']}")
    print("資料取得狀態：")
    print(f"  上市公司清單：{twse.listing_status}")
    for res in [prices, *results.values()]:
        print(f"  {res.name}：{res.status_text}")
        if not res.ok and res.meta.error_message and res.reason != res.meta.error_message:
            print(f"    原始訊息：{res.meta.error_message}")
    for note in prices.meta.notes:
        print(f"  註：{note}")
    _print_market_summary(market)
    print(f"報告：{output}")
    return EXIT_OK


def _market_data(
    twse: TwseClient, finmind: FinMindClient, company: ListedCompany, prices: DatasetResult, today: date
) -> MarketData:
    """大盤、類股、同業。請求排在本股所有資料之後；任何失敗只影響對應區塊。"""
    base_date = report_base_date(prices)
    data = MarketData(taiex=twse.taiex_months(base_date), sector_name=market_context.sector_index_for(company.industry_code))
    if data.sector_name:
        calendar = market_context.trading_dates(data.taiex.frame, base_date) if data.taiex.ok else []
        if not data.taiex.ok:
            data.sector_skipped = "加權指數無法取得"
        elif not calendar or calendar[0] != base_date:
            data.sector_skipped = "加權指數查無報告基準日"
        else:
            dates = [base_date] + [d for d in market_context.target_dates(calendar).values() if d]
            data.sector = twse.sector_closes(data.sector_name, dates)
    data.closes = twse.stock_day_all()
    if not data.closes.ok:
        return data
    data.candidates = peers.candidates(twse.companies, data.closes.frame, company.code, company.industry_code)
    data.self_candidate = peers.self_candidate(company, data.closes.frame)
    for cand in peers.select(data.candidates):  # 依推估市值由大到小請求
        data.peers.append(PeerData(cand, finmind.fetch_peer(cand.code, today)))
    return data


def _print_market_summary(market: MarketData) -> None:
    print(f"  加權指數：{market.taiex.status_text}")
    if market.sector is not None:
        print(f"  類股指數（{market.sector_name}）：{sector_status(market.sector)}")
    elif market.sector_name is None:
        print("  類股指數：此產業別無對應類股指數")
    else:
        print(f"  類股指數（{market.sector_name}）：未取得（{market.sector_skipped}）")
    print(f"  全市場收盤行情：{market.closes.status_text}")
    if market.peers:
        print("同業資料取得狀態：")
        for peer in market.peers:
            bad = [f"{r.name}（{r.reason}）" for r in peer.results.values() if not r.ok]
            status = "成功" if not bad else "無法取得：" + "、".join(bad)
            print(f"  {peer.candidate.code} {peer.candidate.name}：{status}")


if __name__ == "__main__":
    sys.exit(main())
