"""產生技術指標測試資料與期望值（不連網）。

用法：uv run python scripts/gen_technical_fixture.py

期望值以純 Python 迴圈逐條照 spec 公式計算，不使用 pandas，也不 import 產品程式碼，
作為與實作（pandas 版）互相獨立的對照。
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def make_prices() -> list[dict]:
    rng = random.Random(20261204)
    rows = []
    d = date(2025, 10, 1)
    price = 100.0
    i = 0
    while len(rows) < 262:
        if d.weekday() < 5 and not (date(2026, 2, 16) <= d <= date(2026, 2, 17)):  # 只有 3 個交易日的一週
            i += 1
            row = {"date": d, "note": "", "not_comparable": False}
            if 100 <= len(rows) <= 108:  # 9 日價格完全不動
                o = h = low = c = price
            else:
                o = round(price * (1 + rng.uniform(-0.01, 0.01)), 2)
                c = round(o * (1 + rng.uniform(-0.03, 0.03)), 2)
                h = round(max(o, c) * (1 + rng.uniform(0, 0.015)), 2)
                low = round(min(o, c) * (1 - rng.uniform(0, 0.015)), 2)
            row.update(open=o, high=h, low=low, close=c, volume=rng.randint(1_000_000, 9_000_000))
            if len(rows) == 30:  # 無成交日
                row.update(open=None, high=None, low=None, close=None, volume=0)
            if len(rows) == 50:  # 不比價日
                row["not_comparable"] = True
            if len(rows) == 70:  # 有註記
                row["note"] = "**"
            rows.append(row)
            if row["close"] is not None:
                price = row["close"]
        d += timedelta(days=1)
    prev = None
    for row in rows:
        if row["close"] is None:
            row["change"] = None
            continue
        row["change"] = None if row["not_comparable"] or prev is None else round(row["close"] - prev, 2)
        prev = row["close"]
    return rows


def sma(xs, n):
    return [None if i < n - 1 else sum(xs[i - n + 1 : i + 1]) / n for i in range(len(xs))]


def kd(h, low, c, n=9):
    ks, ds = [], []
    k = d = 50.0
    for i in range(len(c)):
        if i < n - 1:
            ks.append(None)
            ds.append(None)
            continue
        hh, ll = max(h[i - n + 1 : i + 1]), min(low[i - n + 1 : i + 1])
        rsv = 50.0 if hh == ll else (c[i] - ll) / (hh - ll) * 100
        k = 2 / 3 * k + 1 / 3 * rsv
        d = 2 / 3 * d + 1 / 3 * k
        ks.append(k)
        ds.append(d)
    return ks, ds


def ema(xs, n):
    out = [None] * len(xs)
    start = next((i for i, x in enumerate(xs) if x is not None), None)
    if start is None or len(xs) - start < n:
        return out
    seed = start + n - 1
    out[seed] = sum(xs[start : seed + 1]) / n
    a = 2 / (n + 1)
    for i in range(seed + 1, len(xs)):
        out[i] = out[i - 1] + a * (xs[i] - out[i - 1])
    return out


def rsi(c, n):
    out = [None] * len(c)
    if len(c) < n + 1:
        return out
    ups = [max(c[i] - c[i - 1], 0) for i in range(1, len(c))]
    dns = [max(c[i - 1] - c[i], 0) for i in range(1, len(c))]
    au, ad = sum(ups[:n]) / n, sum(dns[:n]) / n
    for i in range(n, len(c)):
        if i > n:
            au = (au * (n - 1) + ups[i - 1]) / n
            ad = (ad * (n - 1) + dns[i - 1]) / n
        out[i] = 50.0 if au + ad == 0 else au / (au + ad) * 100
    return out


def main() -> None:
    rows = make_prices()
    with open(OUT / "prices_sample.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["date", "open", "high", "low", "close", "volume", "change", "not_comparable", "note"])
        for r in rows:
            w.writerow([r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"], r["change"], r["not_comparable"], r["note"]])

    valid = [r for r in rows if r["close"] is not None]
    c = [r["close"] for r in valid]
    h = [r["high"] for r in valid]
    low = [r["low"] for r in valid]
    cols = {f"MA{n}": sma(c, n) for n in (5, 20, 60, 120, 240)}
    cols["K"], cols["D"] = kd(h, low, c)
    e12, e26 = ema(c, 12), ema(c, 26)
    dif = [None if a is None or b is None else a - b for a, b in zip(e12, e26)]
    cols["DIF"] = dif
    cols["DEA"] = ema(dif, 9)
    cols["RSI6"], cols["RSI12"] = rsi(c, 6), rsi(c, 12)
    cols["change_pct"] = [
        None if r["change"] is None else round(r["change"] / (r["close"] - r["change"]) * 100, 2) for r in valid
    ]
    with open(OUT / "expected_indicators.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["date", *cols])
        for i, r in enumerate(valid):
            w.writerow([r["date"], *("" if cols[k][i] is None else repr(cols[k][i]) for k in cols)])

    # 週 K 與週 KD
    weeks: dict[date, list[dict]] = {}
    for r in valid:
        weeks.setdefault(r["date"] - timedelta(days=r["date"].weekday()), []).append(r)
    wk = sorted(weeks)
    bars = [
        {
            "week": k,
            "open": weeks[k][0]["open"],
            "high": max(x["high"] for x in weeks[k]),
            "low": min(x["low"] for x in weeks[k]),
            "close": weeks[k][-1]["close"],
            "volume": sum(x["volume"] for x in weeks[k]),
            "days": len(weeks[k]),
        }
        for k in wk
    ]
    wk_k, wk_d = kd([b["high"] for b in bars], [b["low"] for b in bars], [b["close"] for b in bars])
    with open(OUT / "expected_weekly.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["week", "open", "high", "low", "close", "volume", "days", "K", "D"])
        for b, k, d in zip(bars, wk_k, wk_d):
            w.writerow([*b.values(), "" if k is None else repr(k), "" if d is None else repr(d)])


if __name__ == "__main__":
    main()
