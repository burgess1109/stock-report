"""review：評估適用期間已結束的建議紀錄。規則見 openspec/specs/advice-tracking/spec.md。只讀取紀錄，不寫檔。"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import date, datetime

import httpx
import pandas as pd

from stock_report.ai import records
from stock_report.config import TAIPEI
from stock_report.data.cache import FileCache
from stock_report.data.throttle import Throttle
from stock_report.data.twse import StockDayUnavailableError, TwseClient
from stock_report.dates import shift_month
from stock_report.metrics.fundamentals import growth_pct
from stock_report.numbers import to_float

OP_TEXT = {"close_below": "收盤跌破", "close_above": "收盤站上"}


def latest_per_report(recs: list[dict]) -> list[dict]:
    """同一份報告（code、base_date、horizon）只取 rendered_at 最新的一筆。"""
    best: dict[tuple, dict] = {}
    for r in recs:
        k = (r["code"], r["base_date"], r["horizon"])
        if k not in best or r["rendered_at"] > best[k]["rendered_at"]:
            best[k] = r
    return sorted(best.values(), key=lambda r: (r["base_date"], r["code"], r["horizon"]))


def _add_months(d: date, months: int) -> date:
    y, m = shift_month(d.year, d.month, months)
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    raise ValueError(d)


def period_end(record: dict, trading_days: list[date]) -> date | None:
    """期末交易日；資料中還沒有這一天時回傳 None（尚未到期）。"""
    base = date.fromisoformat(record["base_date"])
    after = [d for d in trading_days if d > base]
    count = record["period"]["count"]
    if record["period"]["unit"] == "trading_days":
        return after[count - 1] if len(after) >= count else None
    target = _add_months(base, count)
    return next((d for d in after if d >= target), None)


@dataclass
class Evaluation:
    record: dict
    due: bool
    end_date: date | None = None
    triggered: tuple[date, str] | None = None  # (第一次觸發日, 條件文字)
    outcome: str | None = None  # 一致、不一致、不適用
    return_pct: float | None = None
    notes: list[str] = field(default_factory=list)


def evaluate(record: dict, prices: pd.DataFrame) -> Evaluation:
    """prices 欄位：date、close、not_comparable。收盤價一律未還原。"""
    prices = prices.sort_values("date")
    days = list(prices["date"])
    end = period_end(record, days)
    if end is None:
        return Evaluation(record, due=False)
    base = date.fromisoformat(record["base_date"])
    window = prices[(prices["date"] > base) & (prices["date"] <= end)]
    ev = Evaluation(record, due=True, end_date=end)
    for row in window.itertuples():
        close = to_float(row.close)
        if close is None:
            ev.notes.append(f"{row.date} 無收盤價，略過")
            continue
        for cond in record["invalidations"]:
            value = cond["value"]
            if value is None:
                continue
            hit = close < value if cond["op"] == "close_below" else close > value
            if hit and ev.triggered is None:
                ev.triggered = (row.date, f"{OP_TEXT[cond['op']]} {cond['key']}（{value:,.2f}）")
        if ev.triggered:
            break
    end_close = to_float(prices[prices["date"] == end]["close"].iloc[0])
    ev.return_pct = growth_pct(end_close, record["base_close"])
    direction = record["direction"]
    if direction in ("偏多", "偏空") and end_close is not None and record["base_close"] is not None:
        up = end_close > record["base_close"]
        down = end_close < record["base_close"]
        ev.outcome = "一致" if (up if direction == "偏多" else down) else "不一致"
    else:
        ev.outcome = "不適用"
    if "not_comparable" in window and window["not_comparable"].astype(bool).any():
        ev.notes.append("期間內有除權息，未還原價格可能影響判斷")
    return ev


@dataclass
class Stats:
    due: int
    triggered: int
    judged: int
    consistent: int

    @property
    def trigger_rate(self) -> float | None:
        return round(self.triggered / self.due * 100, 2) if self.due else None

    @property
    def consistency_rate(self) -> float | None:
        return round(self.consistent / self.judged * 100, 2) if self.judged else None


def stats(evals: list[Evaluation], horizon: str) -> Stats:
    due = [e for e in evals if e.due and e.record["horizon"] == horizon]
    judged = [e for e in due if e.outcome in ("一致", "不一致")]
    return Stats(len(due), sum(1 for e in due if e.triggered), len(judged), sum(1 for e in judged if e.outcome == "一致"))


def _months_needed(base_dates: list[date], today: date) -> int:
    earliest = min(base_dates)
    return (today.year - earliest.year) * 12 + today.month - earliest.month + 1


def main(args, http: httpx.Client, now, sleep) -> int:
    recs = records.load()
    if args.code:
        recs = [r for r in recs if r["code"] == args.code]
    if not recs:
        print("尚無建議紀錄")
        return 0
    chosen = latest_per_report(recs)
    today = (now or (lambda: datetime.now(TAIPEI)))().date()
    twse = TwseClient(http, FileCache(args.cache_dir, now=now), Throttle(sleep=sleep), sleep=sleep)
    evals: list[Evaluation] = []
    for code in sorted({r["code"] for r in chosen}):
        mine = [r for r in chosen if r["code"] == code]
        months = _months_needed([date.fromisoformat(r["base_date"]) for r in mine], today)
        try:
            prices = twse.stock_day(code, today, months=months).frame
        except StockDayUnavailableError as exc:
            print(f"{code}：日成交無法取得，略過（{exc}）", file=sys.stderr)
            continue
        evals += [evaluate(r, prices) for r in mine]
    _print(evals)
    return 0


def _print(evals: list[Evaluation]) -> None:
    horizon_text = {"short": "短期", "long": "長期"}
    print("代號  基準日      期間  方向      失效條件                         方向評估  期間漲跌幅")
    for e in evals:
        r = e.record
        head = f"{r['code']:<5} {r['base_date']}  {horizon_text[r['horizon']]}  {r['direction']:<6}"
        if not e.due:
            print(f"{head}  尚未到期")
            continue
        trig = f"已觸發 {e.triggered[0]} {e.triggered[1]}" if e.triggered else "未觸發"
        ret = "—" if e.return_pct is None else f"{e.return_pct:+.2f}%"
        print(f"{head}  {trig:<30}  {e.outcome:<6}  {ret}")
        for n in e.notes:
            print(f"      註：{n}")
    for horizon in ("short", "long"):
        s = stats(evals, horizon)
        tr = "—" if s.trigger_rate is None else f"{s.trigger_rate:.2f}%"
        cr = "—" if s.consistency_rate is None else f"{s.consistency_rate:.2f}%"
        print(f"{horizon_text[horizon]}：到期 {s.due} 筆，觸發率 {tr}，方向一致率 {cr}（分母 {s.judged} 筆，不含不適用）")
