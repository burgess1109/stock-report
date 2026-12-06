from datetime import date, timedelta

import pandas as pd

from stock_report.ai import review as rv


def rec(**kw) -> dict:
    base = {
        "code": "2408", "base_date": "2026-12-04", "horizon": "short", "direction": "偏多", "base_close": 358.5,
        "invalidations": [{"op": "close_below", "key": "ma.20", "value": 2222.25}],
        "period": {"count": 5, "unit": "trading_days"}, "rendered_at": "2026-12-06T10:00:00+08:00",
    }
    base.update(kw)
    return base


def prices(rows) -> pd.DataFrame:
    return pd.DataFrame([{"date": d, "close": c, "not_comparable": nc} for d, c, nc in rows])


def weekdays(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def test_latest_per_report():
    a = rec(rendered_at="2026-12-06T10:00:00+08:00", direction="偏空")
    b = rec(rendered_at="2026-12-06T11:00:00+08:00", direction="偏多")
    c = rec(horizon="long", period={"count": 6, "unit": "months"})
    chosen = rv.latest_per_report([a, b, c])
    assert len(chosen) == 2
    assert next(r for r in chosen if r["horizon"] == "short")["direction"] == "偏多"


def test_short_due_window():
    days = [date(2026, 12, 4)] + weekdays(date(2026, 12, 7), 6)  # 12-07 起的交易日
    p = prices([(d, 2300.0, False) for d in days])
    ev = rv.evaluate(rec(base_close=2300.0, invalidations=[{"op": "close_below", "key": "ma.20", "value": 2222.25}]), p)
    assert ev.due and ev.end_date == date(2026, 12, 11)
    assert ev.triggered is None


def test_not_due_short_and_long():
    p = prices([(d, 100.0, False) for d in [date(2026, 12, 4), date(2026, 12, 7)]])
    assert not rv.evaluate(rec(), p).due
    long = rec(horizon="long", period={"count": 6, "unit": "months"})
    p2 = prices([(d, 100.0, False) for d in weekdays(date(2026, 12, 4), 100) if d < date(2027, 6, 4)])
    assert not rv.evaluate(long, p2).due
    p3 = prices([(d, 100.0, False) for d in weekdays(date(2026, 12, 4), 140)])
    ev = rv.evaluate(long, p3)
    assert ev.due and ev.end_date == date(2027, 6, 4)


def test_triggered_first_date():
    days = [date(2026, 12, 4)] + weekdays(date(2026, 12, 7), 5)
    closes = [2300.0, 2250.0, 2240.0, 2210.0, 2200.0, 2300.0]
    p = prices(list(zip(days, closes, [False] * 6)))
    ev = rv.evaluate(rec(base_close=2300.0), p)
    assert ev.triggered == (date(2026, 12, 9), "收盤跌破 ma.20（2,222.25）")


def test_direction_consistent():
    days = [date(2026, 12, 4)] + weekdays(date(2026, 12, 7), 5)
    closes = [358.5, 360.0, 365.0, 368.0, 370.0, 372.0]
    p = prices(list(zip(days, closes, [False] * 6)))
    ev = rv.evaluate(rec(invalidations=[{"op": "close_below", "key": "ma.20", "value": 300.0}]), p)
    assert ev.outcome == "一致" and ev.return_pct == 3.77


def test_neutral_not_judged_and_ex_dividend_note():
    days = [date(2026, 12, 4)] + weekdays(date(2026, 12, 7), 5)
    flags = [False, False, True, False, False, False]
    p = prices(list(zip(days, [358.5] * 6, flags)))
    ev = rv.evaluate(rec(direction="盤整觀察", invalidations=[]), p)
    assert ev.outcome == "不適用"
    assert "期間內有除權息，未還原價格可能影響判斷" in ev.notes


def test_stats():
    evals = []
    for i in range(10):
        ev = rv.Evaluation(rec(), due=True)
        ev.triggered = (date(2026, 12, 9), "x") if i < 3 else None
        ev.outcome = "不適用" if i >= 8 else ("一致" if i < 5 else "不一致")
        evals.append(ev)
    s = rv.stats(evals, "short")
    assert (s.trigger_rate, s.consistency_rate) == (30.00, 62.50)


def test_no_records(capsys, tmp_path):
    from stock_report.cli import main

    assert main(["review"]) == 0
    assert "尚無建議紀錄" in capsys.readouterr().out


def test_review_cli_not_due(tmp_path, capsys):
    """render 後立即 review：兩筆都尚未到期，且 review 不修改紀錄檔。"""
    from pathlib import Path

    from conftest import FIXTURES
    from report_helpers import NOW
    from stock_report.cli import main
    from test_cli import FakeNet, run, wide_net

    assert run(tmp_path, wide_net(), "2330") == 0
    assert main(["render", "2330", "--analysis", str(FIXTURES / "ai" / "analysis_valid.md")]) == 0
    before = Path("records/advice.jsonl").read_text()
    net = FakeNet()
    code = main(["review", "--cache-dir", str(tmp_path / "cache")], http=net.client(), now=lambda: NOW, sleep=lambda s: None)
    out = capsys.readouterr().out
    assert code == 0
    assert out.count("尚未到期") == 2
    assert Path("records/advice.jsonl").read_text() == before
