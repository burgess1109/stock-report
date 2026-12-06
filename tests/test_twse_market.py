from datetime import date

import httpx
import pytest

from stock_report.data.models import DatasetStatus
from twse_helpers import FakeTwse, at, make_client

BASE = date(2026, 12, 4)
DATES = [date(2026, 12, 4), date(2026, 11, 27), date(2026, 11, 6), date(2026, 9, 4), date(2026, 6, 10)]


# ---- 2.1 加權指數 ----


def test_taiex_months_requests_8_months(tmp_path):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    r = client.taiex_months(BASE)
    months = [q.url.params["date"][:6] for q in fake.requests]
    # 由新到舊請求
    assert months == ["202612", "202611", "202610", "202609", "202608", "202607", "202606", "202605"]
    assert r.ok and r.meta.latest_date == BASE
    row = r.frame[r.frame["date"] == BASE].iloc[0]
    assert row["close"] == 40963.46  # 千分位與民國日期


def test_taiex_past_months_cached(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    client.taiex_months(BASE)
    fake.requests.clear()
    clock.dt = at(2026, 12, 7, 15)
    client.taiex_months(date(2026, 12, 7))
    assert [q.url.params["date"][:6] for q in fake.requests] == ["202612"]


def test_taiex_unavailable_does_not_raise(tmp_path):
    fake = FakeTwse()
    fake.fail_all = True
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    r = client.taiex_months(BASE)
    assert r.status is DatasetStatus.UNAVAILABLE_ERROR and "連線失敗" in r.status_text


def test_taiex_month_without_data_not_cached(tmp_path):
    fake = FakeTwse()
    fake.status_override["taiex_202612"] = {"stat": "很抱歉，沒有符合條件的資料!"}
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 1, 9))  # 12 月尚未發布
    r = client.taiex_months(date(2026, 12, 1))
    assert "202612" in [q.url.params["date"][:6] for q in fake.requests]
    assert r.ok and r.meta.latest_date == date(2026, 11, 30)
    assert not (tmp_path / "twse" / "MI_5MINS_HIST" / "202612.json").exists()
    assert (tmp_path / "twse" / "MI_5MINS_HIST" / "202611.json").exists()


# ---- 2.2 類股指數 ----


def test_sector_only_requested_dates(tmp_path):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    sc = client.sector_closes("半導體類指數", DATES)
    assert sorted(q.url.params["date"] for q in fake.requests) == sorted(d.strftime("%Y%m%d") for d in DATES)
    assert sc.closes[BASE] == 1408.71
    assert sc.reasons == {}


def test_sector_cached_permanently_and_shared(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    client.sector_closes("半導體類指數", DATES)
    fake.requests.clear()
    clock.dt = at(2027, 3, 1, 20)
    sc = client.sector_closes("金融保險類指數", DATES)  # 同一份回應含全部類股
    assert fake.requests == []
    assert sc.closes[BASE] == 3173.46 and sc.meta.from_cache


def test_sector_one_date_fails(tmp_path):
    fake = FakeTwse()
    fake.fail_dates.add("20260610")
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    sc = client.sector_closes("半導體類指數", DATES)
    assert sc.closes[date(2026, 6, 10)] is None and "連線失敗" in sc.reasons[date(2026, 6, 10)]
    assert sc.closes[BASE] == 1408.71


def test_sector_missing_index_and_no_data_not_cached(tmp_path):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    sc = client.sector_closes("不存在類指數", [BASE, date(2026, 12, 5)])  # 12-05 為星期六，無資料
    assert sc.reasons[BASE] == "回應中找不到不存在類指數"
    assert sc.reasons[date(2026, 12, 5)] == "當日查無價格指數資料"
    assert not (tmp_path / "twse" / "MI_INDEX" / "20261205.json").exists()


# ---- 2.3 全市場收盤行情 ----


def test_stock_day_all_parse(tmp_path):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    r = client.stock_day_all()
    assert r.ok and r.meta.latest_date == BASE  # 1151204
    row = r.frame[r.frame["code"] == "2408"].iloc[0]
    assert row["close"] == 358.50


def test_stock_day_all_blank_close_is_missing(tmp_path):
    fake = FakeTwse()
    orig = fake.handler

    def blank(request):
        if request.url.path.endswith("STOCK_DAY_ALL"):
            fake.requests.append(request)
            return httpx.Response(200, json=[{"Date": "1151204", "Code": "9999", "ClosingPrice": ""}])
        return orig(request)

    fake.handler = blank
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    r = client.stock_day_all()
    assert r.frame.iloc[0]["close"] is pd_na()


def pd_na():
    import pandas as pd

    return pd.NA


def test_stock_day_all_expires_at_1430(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    client.stock_day_all()
    n = len(fake.requests)
    clock.dt = at(2026, 12, 7, 14, 0)
    client.stock_day_all()
    assert len(fake.requests) == n
    clock.dt = at(2026, 12, 7, 14, 31)
    client.stock_day_all()
    assert len(fake.requests) == n + 1


def test_taiex_short_row_is_unavailable_not_crash(tmp_path):
    from twse_helpers import load_fixture

    fake = FakeTwse()
    bad = load_fixture("taiex_202612.json")
    bad["data"][0] = bad["data"][0][:3]
    fake.status_override["taiex_202612"] = bad
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    r = client.taiex_months(BASE)
    assert r.status is DatasetStatus.UNAVAILABLE_ERROR and "欄位數不足" in r.status_text


def test_sector_short_row_is_reason_not_crash(tmp_path):
    from twse_helpers import load_fixture

    fake = FakeTwse()
    orig = fake.handler

    def short(request):
        if request.url.path.endswith("MI_INDEX"):
            fake.requests.append(request)
            body = load_fixture("mi_index_20261204.json")
            body["tables"][0]["data"][0] = ["只有一欄"]
            return httpx.Response(200, json=body)
        return orig(request)

    fake.handler = short
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    sc = client.sector_closes("半導體類指數", [BASE])
    assert sc.closes[BASE] is None and "欄位數不足" in sc.reasons[BASE]
    assert not (tmp_path / "twse" / "MI_INDEX" / "20261204.json").exists()


def test_stock_day_all_empty_not_cached(tmp_path):
    fake = FakeTwse()
    orig = fake.handler

    def empty(request):
        if request.url.path.endswith("STOCK_DAY_ALL"):
            fake.requests.append(request)
            return httpx.Response(200, json=[])
        return orig(request)

    fake.handler = empty
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    r = client.stock_day_all()
    assert r.status_text == "無法取得：全市場收盤行情回應為空"
    assert not (tmp_path / "twse" / "STOCK_DAY_ALL" / "latest.json").exists()


def test_stock_day_all_empty_falls_back_to_stale(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    client.stock_day_all()
    orig = fake.handler

    def empty(request):
        if request.url.path.endswith("STOCK_DAY_ALL"):
            fake.requests.append(request)
            return httpx.Response(200, json=[])
        return orig(request)

    fake.handler = empty
    clock.dt = at(2026, 12, 7, 15)
    client2, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 15))
    r = client2.stock_day_all()
    assert r.ok and "回應為空" in r.meta.stale_reason


def busy_month(fake, ym):
    fake.status_override[f"taiex_{ym}"] = {"stat": "很抱歉，目前線上人數過多，請您稍候再試"}


def test_taiex_oldest_month_fails_keeps_newer(tmp_path):
    fake = FakeTwse()
    busy_month(fake, "202605")
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    r = client.taiex_months(BASE)
    assert r.ok
    assert r.frame["date"].min() >= date(2026, 6, 1)
    assert r.meta.notes and "2026-05 及更早月份" in r.meta.notes[0]


def test_taiex_middle_month_fails_drops_older(tmp_path):
    fake = FakeTwse()
    busy_month(fake, "202609")
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    r = client.taiex_months(BASE)
    assert r.frame["date"].min() >= date(2026, 10, 1)  # 不跳過 9 月去用更早的月份，避免日期錯位
    months = [q.url.params["date"][:6] for q in fake.requests]
    assert months == ["202612", "202611", "202610", "202609"]


def test_taiex_newest_month_fails_is_unavailable(tmp_path):
    fake = FakeTwse()
    busy_month(fake, "202612")
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 6, 10))
    assert not client.taiex_months(BASE).ok
