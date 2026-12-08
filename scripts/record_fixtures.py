"""一次性錄製測試用的真實回應，存到 tests/fixtures/。

用法：uv run python scripts/record_fixtures.py [twse|finmind|fundamentals|market|screen|screen_per|all]

會連網；遵守證交所 3 秒請求間隔。token 只放在 header，不會寫進 fixture。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

from stock_report.config import finmind_token
from stock_report.data.finmind import API_URL as FINMIND
from stock_report.data.finmind import BALANCE, CASH_FLOW, INCOME, SHAREHOLDING, SHORT_SALE, STATEMENT_TYPES
from stock_report.data.http import send
from stock_report.data.throttle import Throttle
from stock_report.data.twse import BWIBBU_ALL_URL as BWIBBU_ALL
from stock_report.data.twse import DAILY_ALL_TABLE
from stock_report.data.twse import INCOME_ALL_URL as INCOME_ALL
from stock_report.data.twse import LISTING_URL as LISTING
from stock_report.data.twse import OPERATING_INCOME_FIELD
from stock_report.data.twse import MI_INDEX_URL as MI_INDEX
from stock_report.data.twse import PRICE_INDEX_TABLE as PRICE_TABLE
from stock_report.data.twse import STOCK_DAY_ALL_URL as STOCK_DAY_ALL
from stock_report.data.twse import TAIEX_URL as TAIEX
from stock_report.data.twse import STOCK_DAY_URL as STOCK_DAY

ROOT = Path(__file__).resolve().parents[1] / "tests" / "fixtures"

throttle = Throttle()
client = httpx.Client(timeout=30, headers={"User-Agent": "stock-report fixture recorder"})


def get(url: str, params: dict | None = None, headers: dict | None = None) -> httpx.Response:
    resp = send(client, throttle, url, params, headers)
    print(resp.status_code, resp.request.url)
    return resp


def save(rel: str, payload, status: int | None = None) -> None:
    path = ROOT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    body = payload if status is None else {"http_status": status, "body": payload}
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")


def record_twse() -> None:
    listing = get(LISTING).json()
    # 只保留測試需要的幾家，避免 fixture 過大
    keep = {"2330", "2408", "1101", "2317", "2881"}
    fields = ["出表日期", "公司代號", "公司名稱", "公司簡稱", "產業別", "上市日期", "已發行普通股數或TDR原股發行股數"]
    save("twse/listing.json", [{k: row.get(k) for k in fields} for row in listing if row.get("公司代號") in keep])
    print("listing fields:", list(listing[0].keys()))

    for code, ym in [("2330", "20261001"), ("2330", "20261101"), ("2408", "20260701")]:
        save(f"twse/stock_day_{code}_{ym[:6]}.json", get(STOCK_DAY, {"date": ym, "stockNo": code, "response": "json"}).json())
    # stat 不為 OK 的回應：未來月份
    save("twse/stock_day_2330_209901.json", get(STOCK_DAY, {"date": "20990101", "stockNo": "2330", "response": "json"}).json())


def record_finmind() -> None:
    token = finmind_token()
    headers = {"Authorization": f"Bearer {token}"} if token else None
    for dataset, start in [
        ("TaiwanStockInstitutionalInvestorsBuySell", "2026-11-01"),
        ("TaiwanStockMarginPurchaseShortSale", "2026-11-01"),
        ("TaiwanStockMonthRevenue", "2023-11-01"),
        ("TaiwanStockPER", "2026-10-01"),
        ("TaiwanStockDividend", "2016-01-01"),
    ]:
        resp = get(FINMIND, {"dataset": dataset, "data_id": "2330", "start_date": start, "end_date": "2026-12-04"}, headers)
        save(f"finmind/{dataset}_2330.json", resp.json())
    # 權限不足：刻意不帶 data_id，只為取得錯誤回應
    resp = get(FINMIND, {"dataset": "TaiwanStockInstitutionalInvestorsBuySell", "start_date": "2026-12-01"}, headers)
    save("finmind/error_permission.json", resp.json(), status=resp.status_code)
    print("anonymous" if token is None else "with token", resp.status_code, resp.json().get("msg"))


def record_fundamentals() -> None:
    """財報三表只保留 STATEMENT_TYPES 列出的科目，控制 fixture 大小。"""
    token = finmind_token()
    headers = {"Authorization": f"Bearer {token}"} if token else None
    jobs = [
        ("2408", INCOME, "2015-01-01"),
        ("2408", BALANCE, "2015-01-01"),
        ("2408", CASH_FLOW, "2015-01-01"),
        ("2408", SHAREHOLDING, "2026-08-06"),
        ("2408", SHORT_SALE, "2026-08-06"),
        ("2881", INCOME, "2025-01-01"),
        ("2881", BALANCE, "2025-01-01"),
        ("2881", CASH_FLOW, "2025-01-01"),
    ]
    for code, dataset, start in jobs:
        body = get(FINMIND, {"dataset": dataset, "data_id": code, "start_date": start, "end_date": "2026-12-04"}, headers).json()
        if dataset in STATEMENT_TYPES:
            keep = set(STATEMENT_TYPES[dataset])
            body["data"] = [row for row in body.get("data") or [] if row.get("type") in keep]
        save(f"finmind/{dataset}_{code}.json", body)
        print(" ", dataset, code, len(body.get("data") or []))


def record_market() -> None:
    """加權指數 8 個月份、以加權指數為日曆往前第 0/5/20/60/120 個交易日的類股指數、產業別 24 與 17 的全市場收盤行情與清單。"""
    from stock_report.data.twse import roc_to_date

    dates = []
    for ym in ("202605", "202606", "202607", "202608", "202609", "202610", "202611", "202612"):
        body = get(TAIEX, {"date": f"{ym}01", "response": "json"}).json()
        save(f"twse/taiex_{ym}.json", body)
        dates += [roc_to_date(row[0]) for row in body.get("data") or []]
    dates = sorted(d for d in dates if d.isoformat() <= "2026-12-04")[::-1]
    for n in (0, 5, 20, 60, 120):
        d = dates[n]
        body = get(MI_INDEX, {"date": d.strftime("%Y%m%d"), "type": "IND", "response": "json"}).json()
        # 只保留價格指數(臺灣證券交易所)那張表，控制 fixture 大小
        body["tables"] = [t for t in body.get("tables") or [] if PRICE_TABLE in (t.get("title") or "")]
        save(f"twse/mi_index_{d:%Y%m%d}.json", body)
        print(f"  第 {n} 個交易日 {d}")
    listing = get(LISTING).json()
    keep = {row["公司代號"] for row in listing if row.get("產業別") in ("24", "17")}
    fields = ["出表日期", "公司代號", "公司名稱", "公司簡稱", "產業別", "上市日期", "已發行普通股數或TDR原股發行股數"]
    save("twse/listing_24_17.json", [{k: row.get(k) for k in fields} for row in listing if row["公司代號"] in keep])
    all_ = get(STOCK_DAY_ALL).json()
    save("twse/stock_day_all_24_17.json", [row for row in all_ if row.get("Code") in keep])
    print(f"  產業別 24、17 共 {len(keep)} 家")


def record_screen() -> None:
    """全市場篩選：本益比、一般業損益表、2 個交易日的每日收盤行情；只保留 listing_24_17.json 中的公司。"""
    keep = {row["公司代號"] for row in json.loads((ROOT / "twse" / "listing_24_17.json").read_text(encoding="utf-8"))}
    bwibbu = get(BWIBBU_ALL).json()
    save("twse/bwibbu_all_24_17.json", [row for row in bwibbu if row.get("Code") in keep])
    fields = ["出表日期", "年度", "季別", "公司代號", "公司名稱", OPERATING_INCOME_FIELD]
    income = get(INCOME_ALL).json()
    save("twse/income_all_24_17.json", [{k: row.get(k) for k in fields} for row in income if row.get("公司代號") in keep])
    for d in ("20261204", "20261203"):
        body = get(MI_INDEX, {"date": d, "type": "ALLBUT0999", "response": "json"}).json()
        for t in body.get("tables") or []:
            if DAILY_ALL_TABLE in (t.get("title") or ""):
                t["data"] = [r for r in t.get("data") or [] if r and r[0] in keep]
            else:
                t["data"] = []  # 其他表格只保留標題，用來測試以標題辨識表格
        save(f"twse/mi_index_all_{d}.json", body)
    print(f"  共 {len(keep)} 家；本益比 {sum(r.get('Code') in keep for r in bwibbu)} 筆、損益表 {sum(r.get('公司代號') in keep for r in income)} 筆")


def record_screen_per() -> None:
    """篩選的估值歷史下限需要 3 年以上的本益比：2408 的 10 年 TaiwanStockPER。"""
    token = finmind_token()
    headers = {"Authorization": f"Bearer {token}"} if token else None
    params = {"dataset": "TaiwanStockPER", "data_id": "2408", "start_date": "2016-12-04", "end_date": "2026-12-04"}
    body = get(FINMIND, params, headers).json()
    save("finmind/TaiwanStockPER_2408.json", body)
    rows = body.get("data") or []
    print(f"  {len(rows)} 筆，{rows[0]['date'] if rows else '—'} ～ {rows[-1]['date'] if rows else '—'}")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("twse", "all"):
        record_twse()
    if which in ("finmind", "all"):
        record_finmind()
    if which in ("fundamentals", "all"):
        record_fundamentals()
    if which in ("market", "all"):
        record_market()
    if which in ("screen", "all"):
        record_screen()
    if which in ("screen_per", "all"):
        record_screen_per()
