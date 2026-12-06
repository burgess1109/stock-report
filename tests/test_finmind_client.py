from datetime import date, datetime

import httpx

from finmind_helpers import FakeFinMind, error, load, make_client
from stock_report.config import TAIPEI
from stock_report.data.finmind import (
    BALANCE,
    CASH_FLOW,
    DIVIDEND,
    INCOME,
    INSTITUTIONAL,
    MARGIN,
    PER,
    REVENUE,
    SHAREHOLDING,
    SHORT_SALE,
    classify,
)
from stock_report.data.models import DatasetStatus

TODAY = date(2026, 12, 4)


def test_query_carries_data_id_and_dates(tmp_path):
    fake = FakeFinMind()
    make_client(tmp_path, fake).fetch(PER, "2330", date(2023, 12, 4), TODAY)
    params = fake.requests[0].url.params
    assert params["data_id"] == "2330"
    assert params["start_date"] == "2023-12-04"
    assert params["end_date"] == "2026-12-04"


def test_token_only_in_header(tmp_path):
    fake = FakeFinMind()
    client = make_client(tmp_path, fake, token="SECRET-TOKEN")
    client.fetch(PER, "2330", date(2023, 12, 4), TODAY)
    req = fake.requests[0]
    assert req.headers["Authorization"] == "Bearer SECRET-TOKEN"
    assert "SECRET-TOKEN" not in str(req.url)
    for f in tmp_path.rglob("*.json"):
        assert "SECRET-TOKEN" not in f.read_text()


def test_anonymous_without_token(tmp_path):
    fake = FakeFinMind()
    client = make_client(tmp_path, fake)
    assert client.anonymous
    client.fetch(PER, "2330", date(2023, 12, 4), TODAY)
    assert "Authorization" not in fake.requests[0].headers


def test_permission_reported_with_raw_message_and_no_fallback(tmp_path):
    fake = FakeFinMind()
    fake.override[PER] = error("error_permission.json")
    result = make_client(tmp_path, fake).fetch(PER, "2330", date(2023, 12, 4), TODAY)
    assert result.status is DatasetStatus.UNAVAILABLE_PERMISSION
    assert result.status_text == "無法取得：FinMind 方案權限不足"
    assert result.meta.error_message.startswith("Your level is")
    # 只有那一次 FinMind 請求，沒有改向其他來源或重試
    assert [r.url.host for r in fake.requests] == ["api.finmindtrade.com"]
    assert not list(tmp_path.rglob("*.json"))  # 失敗回應不寫入快取


def test_quota_stops_further_requests(tmp_path):
    fake = FakeFinMind()
    fake.override[MARGIN] = error("error_quota_synthetic.json")
    client = make_client(tmp_path, fake)
    results = client.fetch_all("2330", TODAY)
    # 依序：法人成功、融資額度用完，其後不再發出請求
    assert fake.datasets() == [INSTITUTIONAL, MARGIN]
    assert results[INSTITUTIONAL].ok
    for ds in (MARGIN, PER, REVENUE):
        assert results[ds].status is DatasetStatus.UNAVAILABLE_QUOTA
        assert results[ds].status_text == "無法取得：FinMind 請求額度已用完"


def test_other_error_keeps_message(tmp_path):
    fake = FakeFinMind()
    fake.override[PER] = (400, {"msg": "something odd", "status": 400})
    result = make_client(tmp_path, fake).fetch(PER, "2330", date(2023, 12, 4), TODAY)
    assert result.status is DatasetStatus.UNAVAILABLE_ERROR
    assert result.status_text == "無法取得：something odd"


def test_connection_failure_is_error_status(tmp_path):
    fake = FakeFinMind()

    def boom(request):
        fake.requests.append(request)
        raise httpx.ConnectError("x", request=request)

    fake.handler = boom
    result = make_client(tmp_path, fake).fetch(PER, "2330", date(2023, 12, 4), TODAY)
    assert result.status is DatasetStatus.UNAVAILABLE_ERROR
    assert "連線失敗" in result.status_text
    assert len(fake.requests) == 3  # 1 次 + 重試 2 次


def test_same_day_rerun_uses_cache(tmp_path):
    fake = FakeFinMind()
    client = make_client(tmp_path, fake)
    client.fetch_all("2330", TODAY)
    n = len(fake.requests)
    results = client.fetch_all("2330", TODAY)
    assert len(fake.requests) == n
    assert all(r.meta.from_cache for r in results.values())


def test_empty_data_is_unavailable_and_not_cached(tmp_path):
    fake = FakeFinMind()
    fake.override[PER] = (200, {"msg": "success", "status": 200, "data": []})
    result = make_client(tmp_path, fake).fetch(PER, "2330", date(2023, 12, 4), TODAY)
    assert result.status is DatasetStatus.UNAVAILABLE_ERROR
    assert result.status_text == "無法取得：查無資料"
    assert not list(tmp_path.rglob("*.json"))


def test_malformed_data_is_unavailable_not_crash(tmp_path):
    fake = FakeFinMind()
    fake.override[PER] = (200, {"msg": "success", "status": 200, "data": [{"date": "N/A", "PER": 1, "PBR": 1, "dividend_yield": 1}]})
    result = make_client(tmp_path, fake).fetch(PER, "2330", date(2023, 12, 4), TODAY)
    assert result.status is DatasetStatus.UNAVAILABLE_ERROR
    assert result.status_text.startswith("無法取得：資料格式異常")
    assert "N/A" in result.status_text
    assert not list(tmp_path.rglob("*.json"))


def test_next_day_still_valid_cache_makes_no_request(tmp_path):
    # 星期五 21:30 取得融資融券，星期六重跑：查詢起始日不同，但快取仍有效且涵蓋所需期間
    fake = FakeFinMind()
    fri = datetime(2026, 12, 4, 21, 30, tzinfo=TAIPEI)
    sat = datetime(2026, 12, 5, 10, 0, tzinfo=TAIPEI)
    make_client(tmp_path, fake, now=fri).fetch_all("2330", fri.date())
    n = len(fake.requests)
    results = make_client(tmp_path, fake, now=sat).fetch_all("2330", sat.date())
    # 只有每日 00:00 視為更新點的月營收、股利、財報三表會重抓；星期一至五更新的資料集走快取
    assert sorted(fake.datasets()[n:]) == sorted([REVENUE, DIVIDEND, INCOME, BALANCE, CASH_FLOW])
    for ds in (INSTITUTIONAL, MARGIN, PER, SHAREHOLDING, SHORT_SALE):
        assert results[ds].meta.from_cache


def test_cache_not_covering_period_refetches(tmp_path):
    fake = FakeFinMind()
    client = make_client(tmp_path, fake)
    client.fetch(PER, "2330", date(2025, 1, 1), TODAY)
    client.fetch(PER, "2330", date(2023, 12, 4), TODAY)  # 需要更早的資料
    assert len(fake.requests) == 2


def test_frame_filtered_to_requested_start(tmp_path):
    fake = FakeFinMind()
    client = make_client(tmp_path, fake)
    result = client.fetch(PER, "2330", date(2026, 11, 1), TODAY)
    assert min(result.frame["date"]) >= date(2026, 11, 1)


def test_classify_parses_once():
    resp = httpx.Response(200, json={"status": 200, "msg": "success", "data": [1]})
    status, msg, body = classify(resp)
    assert status is DatasetStatus.OK and body["data"] == [1]


def _stale_setup(tmp_path, fake):
    fri = datetime(2026, 12, 4, 22, tzinfo=TAIPEI)
    mon = datetime(2026, 12, 7, 22, tzinfo=TAIPEI)
    make_client(tmp_path, fake, now=fri).fetch(PER, "2330", date(2023, 12, 4), TODAY)
    return make_client(tmp_path, fake, now=mon)


def test_connection_failure_uses_stale_cache(tmp_path):
    fake = FakeFinMind()
    _stale_setup(tmp_path, fake)

    def boom(request):
        raise httpx.ConnectError("x", request=request)

    fake.handler = boom  # MockTransport 在建立 client 時綁定 handler，所以要先換再建立
    client = make_client(tmp_path, fake, now=datetime(2026, 12, 7, 22, tzinfo=TAIPEI))
    result = client.fetch(PER, "2330", date(2023, 12, 7), date(2026, 12, 7))
    assert result.ok and result.meta.from_cache
    assert result.meta.stale_reason.startswith("連線失敗")
    assert result.status_text.startswith("成功（使用過期快取，取得時間 2026-12-04 22:00")


def test_permission_does_not_use_stale_cache(tmp_path):
    fake = FakeFinMind()
    client = _stale_setup(tmp_path, fake)
    fake.override[PER] = error("error_permission.json")
    result = client.fetch(PER, "2330", date(2023, 12, 7), date(2026, 12, 7))
    assert result.status is DatasetStatus.UNAVAILABLE_PERMISSION


def test_quota_does_not_use_stale_cache(tmp_path):
    fake = FakeFinMind()
    client = _stale_setup(tmp_path, fake)
    fake.override[PER] = error("error_quota_synthetic.json")
    result = client.fetch(PER, "2330", date(2023, 12, 7), date(2026, 12, 7))
    assert result.status is DatasetStatus.UNAVAILABLE_QUOTA


def test_dividend_rows_with_empty_date_kept(tmp_path):
    from stock_report.metrics.fundamentals import dividend_table

    fake = FakeFinMind()
    data = load("TaiwanStockDividend_2330.json")
    data["data"][-1]["date"] = ""
    fake.override[DIVIDEND] = (200, data)
    result = make_client(tmp_path, fake).fetch(DIVIDEND, "2330", date(2015, 1, 1), TODAY)
    assert len(result.frame) == len(data["data"])
    assert any(g.year == 2026 and round(g.cash, 2) == 7.00 for g in dividend_table(result.frame))
