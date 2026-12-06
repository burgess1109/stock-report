from stock_report.data.models import DatasetResult, DatasetStatus, SourceMeta


def test_ok_status_text_marks_cache():
    r = DatasetResult("日成交", DatasetStatus.OK, SourceMeta("臺灣證券交易所 STOCK_DAY", from_cache=True))
    assert r.ok
    assert r.reason is None
    assert r.status_text == "成功（來自快取）"


def test_permission_reason():
    r = DatasetResult.unavailable(
        "估值", DatasetStatus.UNAVAILABLE_PERMISSION, "FinMind TaiwanStockPER", "Your level is register."
    )
    assert not r.ok
    assert r.status_text == "無法取得：FinMind 方案權限不足"
    assert r.meta.error_message == "Your level is register."


def test_quota_reason():
    r = DatasetResult.unavailable("月營收", DatasetStatus.UNAVAILABLE_QUOTA, "FinMind TaiwanStockMonthRevenue")
    assert r.status_text == "無法取得：FinMind 請求額度已用完"


def test_error_reason_uses_message():
    r = DatasetResult.unavailable("股利", DatasetStatus.UNAVAILABLE_ERROR, "FinMind", "連線失敗")
    assert r.status_text == "無法取得：連線失敗"
