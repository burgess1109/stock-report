from datetime import date

import httpx
import pytest

from stock_report.data.twse import StockDayUnavailableError
from twse_helpers import FakeTwse, at, make_client, stock_day_payload

TODAY = date(2026, 12, 4)


def test_requests_14_months_inclusive(tmp_path):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    result = client.stock_day("2330", TODAY)
    months = fake.stock_day_months()
    assert months[0] == "202511" and months[-1] == "202612"
    assert len(months) == 14
    assert result.ok
    assert result.meta.source == "臺灣證券交易所 STOCK_DAY"
    assert not result.meta.from_cache
    assert list(result.frame["date"]) == sorted(result.frame["date"])


def test_second_run_uses_cache_for_past_months(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    client.stock_day("2330", TODAY)
    fake.requests.clear()
    clock.dt = at(2026, 12, 7, 15)  # 下個交易日盤後
    client.stock_day("2330", date(2026, 12, 7))
    assert fake.stock_day_months() == ["202612"]


def test_same_window_rerun_makes_no_requests(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    client.stock_day("2330", TODAY)
    fake.requests.clear()
    clock.dt = at(2026, 12, 4, 23)
    result = client.stock_day("2330", TODAY)
    assert fake.requests == []
    assert result.meta.from_cache


def test_new_listing_skips_months_before_listing(tmp_path):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    client.stock_day("2330", TODAY, listed_date=date(2026, 9, 15))
    assert fake.stock_day_months() == ["202609", "202610", "202611", "202612"]


def test_current_month_without_data_is_not_error(tmp_path):
    fake = FakeTwse()
    fake.status_override["202612"] = {"stat": "很抱歉，沒有符合條件的資料!", "total": 0}
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 1, 9))
    result = client.stock_day("2330", date(2026, 12, 1))
    assert result.ok
    assert result.meta.notes == []  # 當月尚未發布不需註記
    # 「沒有符合條件的資料」是有效結果，依月份規則快取：同一時段重跑不再請求
    fake.requests.clear()
    client.stock_day("2330", date(2026, 12, 1))
    assert fake.requests == []


def test_past_month_without_data_is_noted_not_error(tmp_path):
    # 整月停止交易：證交所回「沒有符合條件的資料」
    fake = FakeTwse()
    fake.status_override["202605"] = {"stat": "很抱歉，沒有符合條件的資料!", "total": 0}
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    result = client.stock_day("2330", TODAY)
    assert result.ok
    assert result.meta.notes == ["2026-05 查無成交資料"]
    # 依月份規則快取（過去月份永久有效）：之後重跑不再請求，註記仍在
    fake.requests.clear()
    again = client.stock_day("2330", TODAY)
    assert "202605" not in fake.stock_day_months()
    assert again.meta.notes == ["2026-05 查無成交資料"]


def test_other_non_ok_stat_is_error(tmp_path):
    fake = FakeTwse()
    fake.status_override["202605"] = {"stat": "查詢日期小於81年1月4日，請重新查詢!"}
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(StockDayUnavailableError, match="2026-05"):
        client.stock_day("2330", TODAY)


def test_malformed_date_becomes_unavailable(tmp_path):
    fake = FakeTwse()
    bad = stock_day_payload("2330", "202611")
    bad["data"][0][0] = "115/13/40"
    fake.status_override["202611"] = bad
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(StockDayUnavailableError, match="資料格式異常.*115/13/40"):
        client.stock_day("2330", TODAY)


def test_na_price_becomes_unavailable(tmp_path):
    fake = FakeTwse()
    bad = stock_day_payload("2330", "202611")
    bad["data"][0][6] = "N/A"
    fake.status_override["202611"] = bad
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(StockDayUnavailableError, match="資料格式異常"):
        client.stock_day("2330", TODAY)


def test_wrong_shape_cached_payload_is_format_error(tmp_path):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    path = tmp_path / "twse" / "STOCK_DAY"
    path.mkdir(parents=True)
    (path / "2330_202511.json").write_text('{"fetched_at": "2026-12-04T20:00:00+08:00", "params": {}, "payload": [1, 2]}')
    with pytest.raises(StockDayUnavailableError, match="形狀不符"):
        client.stock_day("2330", TODAY)


def test_retries_twice_then_fails(tmp_path):
    fake = FakeTwse()
    fake.fail_months.add("202511")
    client, sleeps, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(StockDayUnavailableError, match="日成交無法取得"):
        client.stock_day("2330", TODAY)
    assert fake.stock_day_months() == ["202511"] * 3
    assert 5.0 in sleeps and 15.0 in sleeps


def test_retry_recovers(tmp_path):
    fake = FakeTwse()
    calls = {"n": 0}
    orig = fake.handler

    def flaky(request):
        if request.url.params.get("date") == "20251101" and calls["n"] == 0:
            calls["n"] += 1
            return httpx.Response(503)
        return orig(request)

    fake.handler = flaky
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    assert client.stock_day("2330", TODAY).ok


def test_no_retry_on_4xx(tmp_path):
    fake = FakeTwse()
    orig = fake.handler

    def forbidden(request):
        orig(request)
        return httpx.Response(403)

    fake.handler = forbidden
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(StockDayUnavailableError):
        client.stock_day("2330", TODAY)
    assert len(fake.requests) == 1


def test_non_json_blocks_further_twse_requests(tmp_path):
    fake = FakeTwse()
    orig = fake.handler

    def html(request):
        orig(request)
        return httpx.Response(200, text="<html>blocked</html>")

    fake.handler = html
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(StockDayUnavailableError, match="不是 JSON"):
        client.stock_day("2330", TODAY)
    n = len(fake.requests)
    with pytest.raises(StockDayUnavailableError):
        client.stock_day("2330", TODAY)
    assert len(fake.requests) == n


def test_network_failure_falls_back_to_stale_cache_and_discloses(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    client.stock_day("2330", TODAY)
    fake.fail_all = True
    clock.dt = at(2026, 12, 7, 15)
    result = client.stock_day("2330", date(2026, 12, 7))
    assert result.ok and result.meta.from_cache
    assert result.meta.stale_reason.startswith("連線失敗")
    assert result.status_text.startswith("成功（使用過期快取，取得時間 2026-12-04 20:00；本次更新失敗：連線失敗")


def test_listing_stale_fallback_discloses(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    client.company("2330")
    assert client.listing_status == "成功（來自網路）"
    fake.fail_all = True
    clock.dt = at(2026, 12, 5, 9)
    client.company("2330")
    assert "使用過期快取" in client.listing_status


def test_all_closes_missing_is_unavailable(tmp_path):
    fake = FakeTwse()
    orig = fake.handler

    def suspended(request):
        resp = orig(request)
        if request.url.host != "www.twse.com.tw":
            return resp
        body = resp.json()
        for row in body.get("data") or []:
            row[3:8] = ["--", "--", "--", "--", " 0.00"]
        return httpx.Response(200, json=body)

    fake.handler = suspended
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(StockDayUnavailableError, match="期間內查無有成交的交易日"):
        client.stock_day("2330", TODAY)


@pytest.mark.parametrize("status", [403, 429])
def test_403_429_block_further_requests(tmp_path, status):
    fake = FakeTwse()
    orig = fake.handler

    def blocked(request):
        orig(request)
        return httpx.Response(status)

    fake.handler = blocked
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(StockDayUnavailableError, match=f"HTTP {status}"):
        client.stock_day("2330", TODAY)
    assert len(fake.requests) == 1
    assert client.blocked


def test_blocked_uses_stale_cache_for_months(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    client.stock_day("2330", TODAY)
    orig = fake.handler
    fake.handler = lambda request: (orig(request), httpx.Response(429))[1]
    fake.requests.clear()
    clock.dt = at(2026, 12, 7, 15)
    client2, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 15))
    result = client2.stock_day("2330", date(2026, 12, 7))
    assert result.ok and "HTTP 429" in result.meta.stale_reason
    assert len(fake.requests) == 1  # 只有過期的當月發出一次請求


def test_busy_stat_uses_stale_cache(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    client.stock_day("2330", TODAY)
    fake.status_override["202612"] = {"stat": "很抱歉，目前線上人數過多，請您稍候再試"}
    clock.dt = at(2026, 12, 7, 15)
    result = client.stock_day("2330", date(2026, 12, 7))
    assert result.ok
    assert "線上人數過多" in result.meta.stale_reason
    assert "使用過期快取" in result.status_text


def test_busy_stat_without_cache_is_error(tmp_path):
    fake = FakeTwse()
    fake.status_override["202612"] = {"stat": "很抱歉，目前線上人數過多，請您稍候再試"}
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(StockDayUnavailableError, match="線上人數過多"):
        client.stock_day("2330", TODAY)
    assert not (tmp_path / "twse" / "STOCK_DAY" / "2330_202612.json").exists()


def test_short_row_is_format_error(tmp_path):
    fake = FakeTwse()
    bad = stock_day_payload("2330", "202611")
    bad["data"][0] = bad["data"][0][:5]
    fake.status_override["202611"] = bad
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(StockDayUnavailableError, match="資料格式異常.*欄位數不足"):
        client.stock_day("2330", TODAY)


def test_short_row_fresh_response_uses_stale(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    client.stock_day("2330", TODAY)
    bad = stock_day_payload("2330", "202612")
    bad["data"][0] = bad["data"][0][:5]
    fake.status_override["202612"] = bad
    clock.dt = at(2026, 12, 7, 15)
    result = client.stock_day("2330", date(2026, 12, 7))
    assert result.ok and "欄位數不足" in result.meta.stale_reason
