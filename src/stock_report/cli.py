"""命令列入口。

結束碼：0 成功；1 必要資料無法取得或其他錯誤；2 命令列參數錯誤（argparse）；3 代號不支援。
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import httpx

from stock_report.config import DEFAULT_CACHE_DIR, DEFAULT_REPORT_DIR, HTTP_TIMEOUT, TAIPEI, finmind_token
from stock_report.data.cache import FileCache
from stock_report.data.finmind import FinMindClient
from stock_report.data.http import RequestFailedError
from stock_report.data.throttle import Throttle
from stock_report.data.twse import (
    StockDayUnavailableError,
    TwseBlockedError,
    TwseClient,
    TwseFormatError,
    UnsupportedCodeError,
)
from stock_report.report.builder import ReportInput, build_context, render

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
    inp = ReportInput(code, company, prices, results, started, listing_status=twse.listing_status)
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
    print(f"報告：{output}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
