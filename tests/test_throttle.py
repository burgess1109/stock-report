import logging

from stock_report.data.throttle import Throttle


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sent: list[float] = []

    def clock(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def send(th: Throttle, fc: FakeClock, host: str) -> None:
    th.wait(host)
    fc.sent.append(fc.t)


def test_twse_requests_spaced_at_least_3s():
    fc = FakeClock()
    th = Throttle(clock=fc.clock, sleep=fc.sleep)
    for _ in range(13):
        send(th, fc, "www.twse.com.tw")
        fc.t += 0.2  # 處理回應的時間
    gaps = [b - a for a, b in zip(fc.sent, fc.sent[1:])]
    assert all(g >= 3.0 for g in gaps)


def test_twse_hosts_share_one_timer():
    fc = FakeClock()
    th = Throttle(clock=fc.clock, sleep=fc.sleep)
    send(th, fc, "openapi.twse.com.tw")
    send(th, fc, "www.twse.com.tw")
    assert fc.sent[1] - fc.sent[0] >= 3.0


def test_interval_below_floor_uses_floor_and_warns(caplog):
    fc = FakeClock()
    with caplog.at_level(logging.WARNING):
        th = Throttle(twse_interval=1.0, clock=fc.clock, sleep=fc.sleep)
    assert th.intervals["twse"] == 3.0
    assert "下限" in caplog.text


def test_larger_interval_is_kept():
    th = Throttle(twse_interval=5.0)
    assert th.intervals["twse"] == 5.0


def test_finmind_independent_of_twse():
    fc = FakeClock()
    th = Throttle(clock=fc.clock, sleep=fc.sleep)
    send(th, fc, "www.twse.com.tw")
    send(th, fc, "api.finmindtrade.com")
    assert fc.sent[1] == fc.sent[0]
