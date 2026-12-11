from datetime import datetime
from zoneinfo import ZoneInfo

from stock_report.config import TAIPEI
from stock_report.data.cache import FileCache, month_policy, permanent, update_at


class Clock:
    def __init__(self, dt: datetime) -> None:
        self.dt = dt

    def __call__(self) -> datetime:
        return self.dt


def at(*args) -> datetime:
    return datetime(*args, tzinfo=TAIPEI)


def test_past_month_is_permanent(tmp_path):
    clock = Clock(at(2026, 12, 2, 10))
    cache = FileCache(tmp_path, now=clock)
    cache.put("twse", "STOCK_DAY", "2330_202511", {"stockNo": "2330"}, {"stat": "OK"})
    clock.dt = at(2027, 6, 1, 20)
    assert cache.get("twse", "STOCK_DAY", "2330_202511", month_policy(2025, 11)) is not None


def test_current_month_expires_after_1430(tmp_path):
    clock = Clock(at(2026, 12, 4, 10))  # 星期五早上
    cache = FileCache(tmp_path, now=clock)
    cache.put("twse", "STOCK_DAY", "2330_202612", {}, {"stat": "OK"})
    clock.dt = at(2026, 12, 4, 14, 0)
    assert cache.get("twse", "STOCK_DAY", "2330_202612", month_policy(2026, 12)) is not None
    clock.dt = at(2026, 12, 4, 14, 31)
    assert cache.get("twse", "STOCK_DAY", "2330_202612", month_policy(2026, 12)) is None


def test_fetched_previous_trading_day_refetches(tmp_path):
    clock = Clock(at(2026, 12, 3, 16))
    cache = FileCache(tmp_path, now=clock)
    cache.put("twse", "STOCK_DAY", "k", {}, {"stat": "OK"})
    clock.dt = at(2026, 12, 4, 15)
    assert cache.get("twse", "STOCK_DAY", "k", month_policy(2026, 12)) is None


def test_same_window_rerun_hits(tmp_path):
    clock = Clock(at(2026, 12, 4, 21, 30))
    cache = FileCache(tmp_path, now=clock)
    cache.put("finmind", "TaiwanStockMarginPurchaseShortSale", "k", {}, {"data": []})
    clock.dt = at(2026, 12, 4, 23, 0)
    assert cache.get("finmind", "TaiwanStockMarginPurchaseShortSale", "k", update_at(21)) is not None


def test_weekend_does_not_expire_weekday_policy(tmp_path):
    clock = Clock(at(2026, 12, 4, 22))  # 星期五
    cache = FileCache(tmp_path, now=clock)
    cache.put("finmind", "X", "k", {}, {})
    clock.dt = at(2026, 12, 6, 22)  # 星期日
    assert cache.get("finmind", "X", "k", update_at(20)) is not None
    clock.dt = at(2026, 12, 7, 20, 1)  # 星期一
    assert cache.get("finmind", "X", "k", update_at(20)) is None


def test_daily_midnight_policy(tmp_path):
    clock = Clock(at(2026, 12, 5, 23))  # 星期六
    cache = FileCache(tmp_path, now=clock)
    cache.put("finmind", "X", "k", {}, {})
    clock.dt = at(2026, 12, 6, 0, 1)
    assert cache.get("finmind", "X", "k", update_at(0, weekdays_only=False)) is None


def test_missing_entry_returns_none(tmp_path):
    cache = FileCache(tmp_path)
    assert cache.get("twse", "STOCK_DAY", "nope", permanent()) is None


def test_token_not_written(tmp_path):
    cache = FileCache(tmp_path)
    cache.put("finmind", "X", "k", {"data_id": "2330", "token": "SECRET123"}, {"data": []})
    text = (tmp_path / "finmind" / "X" / "k.json").read_text()
    assert "SECRET123" not in text
    assert "2330" in text


def test_no_temp_files_left(tmp_path):
    cache = FileCache(tmp_path)
    cache.put("twse", "D", "k", {}, {"a": 1})
    assert [p.name for p in (tmp_path / "twse" / "D").iterdir()] == ["k.json"]


def test_wrong_shape_is_miss(tmp_path):
    d = tmp_path / "twse" / "D"
    d.mkdir(parents=True)
    (d / "a.json").write_text("[1, 2, 3]")
    (d / "b.json").write_text('{"fetched_at": 123, "payload": {}}')
    (d / "c.json").write_text("not json")
    cache = FileCache(tmp_path)
    for key in ("a", "b", "c"):
        assert cache.get("twse", "D", key, permanent()) is None


def test_naive_fetched_at_is_miss(tmp_path):
    d = tmp_path / "twse" / "D"
    d.mkdir(parents=True)
    (d / "k.json").write_text('{"fetched_at": "2026-12-04T20:00:00", "params": {}, "payload": {}}')
    assert FileCache(tmp_path).get("twse", "D", "k", update_at(21)) is None


def test_taipei_expiry_with_utc_now(tmp_path):
    """失效時間依 Asia/Taipei 判斷：以 UTC 表示的「現在」先換算。"""
    utc = ZoneInfo("UTC")
    clock = Clock(at(2026, 12, 7, 10))  # 星期一 Asia/Taipei 10:00 取得本益比資料
    cache = FileCache(tmp_path, now=clock)
    cache.put("twse", "BWIBBU_ALL", "all", {}, {"data": []})
    clock.dt = datetime(2026, 12, 7, 6, 20, tzinfo=utc)  # Asia/Taipei 14:20
    assert cache.get("twse", "BWIBBU_ALL", "all", update_at(14, 30)) is not None
    clock.dt = datetime(2026, 12, 7, 6, 40, tzinfo=utc)  # Asia/Taipei 14:40
    assert cache.get("twse", "BWIBBU_ALL", "all", update_at(14, 30)) is None


def test_taipei_midnight_with_utc_now(tmp_path):
    """UTC 仍是前一天，但 Asia/Taipei 已過午夜：每日 0:00 失效的資料視為過期。"""
    clock = Clock(at(2026, 12, 6, 23, 30))
    cache = FileCache(tmp_path, now=clock)
    cache.put("twse", "t187ap06_L_ci", "all", {}, {"data": []})
    clock.dt = datetime(2026, 12, 6, 16, 10, tzinfo=ZoneInfo("UTC"))  # Asia/Taipei 2026-12-07 00:10
    assert cache.get("twse", "t187ap06_L_ci", "all", update_at(0, weekdays_only=False)) is None


def test_fetched_at_read_back_in_taipei(tmp_path):
    """以 UTC 寫入的舊快取，讀出時換算成 Asia/Taipei；顯示的取得時間一致。"""
    clock = Clock(datetime(2026, 12, 7, 3, 0, tzinfo=ZoneInfo("UTC")))
    cache = FileCache(tmp_path, now=clock)
    put = cache.put("finmind", "X", "k", {}, {})
    assert put.fetched_at.utcoffset().total_seconds() == 8 * 3600
    got = cache.get("finmind", "X", "k", permanent())
    assert got.fetched_at == at(2026, 12, 7, 11) and got.fetched_at.utcoffset().total_seconds() == 8 * 3600
