"""命令列入口。

結束碼：0 成功；1 必要資料無法取得或其他錯誤；2 命令列參數錯誤（argparse）；3 代號不支援；4 analysis.md 未通過檢查。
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

from stock_report.ai import facts, records
from stock_report.ai import render as render_mod
from stock_report.config import DEFAULT_CACHE_DIR, DEFAULT_REPORT_DIR, HTTP_TIMEOUT, TAIPEI, finmind_token
from stock_report.data.cache import FileCache
from stock_report.data import finmind as fm
from stock_report.data.finmind import FinMindClient
from stock_report.data.http import RequestFailedError
from stock_report.data.models import DatasetResult
from stock_report.data.throttle import Throttle
from stock_report.data.twse import (
    DailyTurnoverError,
    ListedCompany,
    StockDayUnavailableError,
    TwseBlockedError,
    TwseClient,
    TwseFormatError,
    UnsupportedCodeError,
)
from stock_report.metrics import market_context, peers
from stock_report.metrics import screen_config
from stock_report.metrics import screener as sc
from stock_report.report import screen_builder
from stock_report.report.builder import (
    MarketData,
    PeerData,
    ReportInput,
    build_context,
    render,
    report_base_date,
    sector_status,
)

EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_UNSUPPORTED, EXIT_ANALYSIS = 0, 1, 2, 3, 4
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
    argv = sys.argv[1:] if argv is None else argv
    clock = now or (lambda: datetime.now(TAIPEI))

    def taipei_now() -> datetime:  # 執行當日、產生時間與快取取得時間一律依 Asia/Taipei；以其他時區傳入的時間先換算
        return clock().astimezone(TAIPEI)

    # 子指令以第一個參數分派；不用 argparse 的 subparsers，以免和既有的位置參數 <代號> 衝突
    if argv and argv[0] in ("render", "review", "screen"):
        try:
            if argv[0] == "render":
                return _render_main(argv[1:])
            if argv[0] == "screen":
                if argv[1:2] == ["render"]:
                    return _screen_render_main(argv[2:])
                return _screen_main(argv[1:], http, taipei_now, sleep)
            return _review_main(argv[1:], http, taipei_now, sleep)
        except Exception as exc:  # 未預期的錯誤：只輸出一行訊息，不印 stack trace
            _err(f"未預期的錯誤：{type(exc).__name__}: {exc}")
            return EXIT_ERROR
    args = build_parser().parse_args(argv)
    if args.debug:
        logging.basicConfig(level=logging.DEBUG, format="%(asctime)s.%(msecs)03d %(name)s %(message)s", datefmt="%H:%M:%S")
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
    else:
        logging.basicConfig(level=logging.WARNING, format="%(message)s")

    owns_http = http is None
    if owns_http:
        http = _http_client()
    try:
        return _run(args, http, taipei_now, sleep)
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
    output = args.output or DEFAULT_REPORT_DIR / f"{code}_{context['base_date']}.html"
    facts_path = facts.facts_path(output)
    facts_text = facts.dumps(facts.build_facts(context, code, company.name, output.name, started))
    context["facts_sha256"] = facts.sha256(facts_text)
    html = render(context)

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
    facts_path.write_text(facts_text, encoding="utf-8")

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
    print(f"事實清單：{facts_path}")
    return EXIT_OK


def _render_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="stock-report render", description="檢查 analysis.md 並合併成含 AI 段落的報告")
    parser.add_argument("code", help="上市股票代號")
    parser.add_argument("--analysis", type=Path, required=True, help="AI 寫的 analysis.md")
    parser.add_argument("--report", type=Path, help="指定報告（預設 reports/ 中該代號最新的報告）")
    parser.add_argument("--output", type=Path, help="輸出路徑（預設 <報告>_ai.html）")
    args = parser.parse_args(argv)
    try:
        report = args.report or render_mod.find_report(args.code.strip(), DEFAULT_REPORT_DIR)
        text = args.analysis.read_text(encoding="utf-8")
        rendered = render_mod.render(report, text, args.output)
    except render_mod.RenderError as exc:
        _err(str(exc))
        return EXIT_ERROR
    except OSError as exc:
        _err(f"無法讀取檔案：{exc}")
        return EXIT_ERROR
    if not rendered.result.ok:
        print(f"analysis.md 未通過檢查，共 {len(rendered.result.issues)} 項：", file=sys.stderr)
        for issue in rendered.result.issues:
            print(f"  {issue}", file=sys.stderr)
        return EXIT_ANALYSIS
    print(f"報告：{rendered.output}")
    try:
        new = records.build_records(rendered.result.parsed, rendered.facts, rendered.output, records.now())
        records.append(new)
    except OSError as exc:
        _err(f"報告已產生，但建議紀錄寫入失敗：{exc}")
        return EXIT_ERROR
    print(f"建議紀錄：{records.RECORDS_PATH}（新增 {len(new)} 筆）")
    return EXIT_OK


def _review_main(argv, http, now, sleep) -> int:
    from stock_report.ai import review

    parser = argparse.ArgumentParser(prog="stock-report review", description="評估到期的建議紀錄")
    parser.add_argument("--code", help="只評估這個代號")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR, help="快取目錄（預設 .cache/）")
    args = parser.parse_args(argv)
    owns_http = http is None
    if owns_http:
        http = _http_client()
    try:
        return review.main(args, http, now, sleep)
    finally:
        if owns_http:
            http.close()


SCREEN_DATASETS = (fm.PER, fm.INCOME, fm.BALANCE, fm.CASH_FLOW, fm.REVENUE)


def _screen_main(argv, http, now, sleep) -> int:
    parser = argparse.ArgumentParser(prog="stock-report screen", description="全市場估值篩選，產生估值偏低候選排序報告")
    parser.add_argument("--output", type=Path, help="報告輸出路徑（預設 reports/screen_<篩選基準日>.html）")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR, help="快取目錄（預設 .cache/）")
    parser.add_argument("--config", type=Path, help="篩選設定檔（預設讀取目前目錄的 screen.toml，不存在時用預設值）")
    args = parser.parse_args(argv)
    try:  # 設定檔在發出任何請求之前檢查
        args.screen_config = screen_config.load(args.config)
    except screen_config.ConfigError as exc:
        _err(str(exc))
        return EXIT_USAGE
    owns_http = http is None
    if owns_http:
        http = _http_client()
    try:
        return _run_screen(args, http, now, sleep)
    finally:
        if owns_http:
            http.close()


def _run_screen(args, http: httpx.Client, now: Callable[[], datetime], sleep: Callable[[float], None]) -> int:
    """請求順序：上市公司清單 → 加權指數 → 本益比 → 一般業損益表 → 每日收盤行情 → FinMind；前五項為必要資料。"""
    cache = FileCache(args.cache_dir, now=now)
    throttle = Throttle(sleep=sleep)
    twse = TwseClient(http, cache, throttle, sleep=sleep)
    finmind = FinMindClient(http, cache, throttle, finmind_token(), sleep=sleep)
    started = now()
    today = started.date()
    days = sc.PARAMS["turnover_days"]

    try:
        listing = twse.listing()
    except (RequestFailedError, TwseBlockedError, TwseFormatError) as exc:
        _err(f"上市公司清單無法取得：{exc}")
        return EXIT_ERROR
    taiex = twse.taiex_months(today, months=1)
    calendar = market_context.trading_dates(taiex.frame, today) if taiex.ok else []
    if taiex.ok and len(calendar) < days + 1:  # 多留一個交易日，供基準日退回前一個交易日
        taiex = twse.taiex_months(today, months=2)
        calendar = market_context.trading_dates(taiex.frame, today) if taiex.ok else []
    if not taiex.ok:
        _err(f"加權指數無法取得：{taiex.reason}")
        return EXIT_ERROR
    if len(calendar) < days:
        _err(f"加權指數只有 {len(calendar)} 個交易日，不足 {days} 個")
        return EXIT_ERROR
    base_date, dates = calendar[0], calendar[:days]
    valuation = twse.valuation_all()
    if not valuation.ok:
        _err(f"本益比、股價淨值比全市場資料無法取得：{valuation.reason}")
        return EXIT_ERROR
    income = twse.income_all()
    if not income.ok:
        _err(f"一般業綜合損益表無法取得：{income.reason}")
        return EXIT_ERROR
    base_note = None
    try:
        try:
            daily = twse.daily_turnover(dates)
        except DailyTurnoverError as exc:
            # 盤中執行時加權指數可能已有當日資料，而每日收盤行情尚未發布：只退回一次
            if not (exc.no_data and exc.day == base_date and len(calendar) > days):
                raise
            base_note = f"{base_date} 的每日收盤行情尚未發布，篩選基準日改為前一個交易日 {calendar[1]}"
            base_date, dates = calendar[1], calendar[1 : days + 1]
            daily = twse.daily_turnover(dates)
    except DailyTurnoverError as exc:
        _err(str(exc))
        return EXIT_ERROR

    cfg = args.screen_config
    if cfg.has_price and daily.close_missing:
        days_text = "、".join(d.isoformat() for d in daily.close_missing)
        _err(f"每日收盤行情缺少「收盤價」欄位：{days_text}，無法套用股價條件（price.min、price.max）")
        return EXIT_ERROR
    if cfg.yield_min is not None and valuation.frame["dividend_yield"].isna().all():
        _err("本益比、殖利率及股價淨值比全市場資料的殖利率全部缺值，無法套用最低殖利率（dividend_yield.min）")
        return EXIT_ERROR
    uni = sc.universe(listing)
    s1 = sc.stage1(uni, valuation.frame, income.frame, daily.turnover, cfg, daily.closes())
    order = sc.ordered(s1)
    if finmind.anonymous:
        print("提示：未設定 FINMIND_TOKEN（.env 或環境變數），目前以匿名身分使用 FinMind 額度（每小時 300 次）。")
    starts = fm.periods(today)
    candidates, results, quota_out, scored = [], {}, False, 0
    for row in order:  # 依相對估值逐家檢查，評分達上限、已檢查達上限或額度用完時停止
        if len(candidates) >= sc.PARAMS["max_checked"] or scored >= sc.PARAMS["max_scored"]:
            break
        res = {ds: finmind.fetch(ds, row.code, starts[ds], today) for ds in SCREEN_DATASETS}
        results[row.code] = res
        cand = sc.Candidate(row)
        candidates.append(cand)
        reason = screen_builder.unscored_reason(res)
        if reason:
            cand.result = sc.Scored(sc.UNSCORED, reason)
            if reason == screen_builder.QUOTA_REASON:
                quota_out = True
                break
            continue
        cand.metrics = sc.stage2_metrics(*(res[ds].frame for ds in SCREEN_DATASETS), base_date)
        cand.result = sc.score(cand.metrics, base_date)
        if cand.result.status == sc.SCORED:
            scored += 1
            cand.flags = sc.risk_flags(cand.metrics)
            cand.risk = sc.risk_level(cand.flags, row.turnover_median)
    sc.rank(candidates)
    limit = min(len(order), sc.PARAMS["max_checked"])
    not_checked = order[len(candidates):limit] if quota_out else []
    over_limit = len(order) - len(candidates) - len(not_checked)

    inp = screen_builder.ScreenInput(
        started, base_date, len(listing), next(iter(listing.values())).as_of if listing else None, twse.listing_status,
        taiex, valuation, income, daily, uni, s1, candidates, over_limit, not_checked, results, base_note, quota_out,
    )
    try:
        context = screen_builder.build_screen_context(inp)
    except screen_builder.FunnelMismatchError as exc:
        _err(str(exc))
        return EXIT_ERROR
    output = args.output or DEFAULT_REPORT_DIR / f"screen_{base_date}.html"
    facts_path = facts.facts_path(output)
    facts_text = facts.dumps(facts.build_screen_facts(context, output.name, started))
    context["facts_sha256"] = facts.sha256(facts_text)
    html = screen_builder.render(context)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
    facts_path.write_text(facts_text, encoding="utf-8")
    _print_screen_summary(inp, context, output, facts_path)
    return EXIT_OK


def _print_screen_summary(inp, context: dict, output: Path, facts_path: Path) -> None:
    print(f"全市場篩選，篩選基準日 {inp.base_date}")
    if inp.base_note:
        print(f"註：{inp.base_note}")
    cfg = inp.stage1.config
    print(f"篩選設定：{cfg.path}" if cfg.path else "篩選設定：未使用設定檔")
    for name, attr, _ in screen_config.ITEMS:
        if name in cfg.explicit:
            print(f"  {name} = {screen_config.format_value(cfg.value(attr))}")
    print("資料取得狀態：")
    for d in context["datasets"]:
        if not d.get("finmind"):  # 執行摘要只列證交所資料集，FinMind 的狀態另行列出
            print(f"  {d['name']}：{d['status']}")
    print("各階段家數：")
    for _, label, n in context["funnel"]:
        print(f"  {label}：{n} 家")
    unscored = [c for c in inp.candidates if c.result.status == sc.UNSCORED]
    quota = [c for c in unscored if c.result.reason == screen_builder.QUOTA_REASON]
    if quota:
        print(f"未評分 {len(quota)} 家：{screen_builder.QUOTA_REASON}")
    if inp.not_checked:
        print(f"未檢查 {len(inp.not_checked)} 家：{screen_builder.QUOTA_REASON}")
    if inp.tentative:
        print("排名為暫定：因額度用完而未評分或未檢查的公司可能評分更高；設定 FINMIND_TOKEN 或稍後重新執行。")
    for c in unscored:
        if c not in quota:
            print(f"  未評分：{c.code} {c.row.name}（{c.result.reason}）")
    print(f"報告：{output}")
    print(f"事實清單：{facts_path}")


def _screen_render_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="stock-report screen render", description="檢查篩選的 analysis.md 並合併 AI 理由")
    parser.add_argument("--analysis", type=Path, required=True, help="AI 寫的 analysis.md")
    parser.add_argument("--report", type=Path, help="指定篩選報告（預設 reports/ 中篩選基準日最新的報告）")
    parser.add_argument("--output", type=Path, help="輸出路徑（預設 <報告>_ai.html）")
    args = parser.parse_args(argv)
    try:
        report = args.report or render_mod.find_screen_report(DEFAULT_REPORT_DIR)
        text = args.analysis.read_text(encoding="utf-8")
        rendered = render_mod.render_screen(report, text, args.output)
    except render_mod.RenderError as exc:
        _err(str(exc))
        return EXIT_ERROR
    except OSError as exc:
        _err(f"無法讀取檔案：{exc}")
        return EXIT_ERROR
    if not rendered.result.ok:
        print(f"analysis.md 未通過檢查，共 {len(rendered.result.issues)} 項：", file=sys.stderr)
        for issue in rendered.result.issues:
            print(f"  {issue}", file=sys.stderr)
        return EXIT_ANALYSIS
    print(f"報告：{rendered.output}")
    return EXIT_OK


def _http_client() -> httpx.Client:
    return httpx.Client(timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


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
