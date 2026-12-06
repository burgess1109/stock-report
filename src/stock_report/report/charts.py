"""產生內嵌 SVG 圖表（不依賴外部函式庫或資源）。

配色只引用 CSS 變數：--up（紅，上漲）、--down（綠，下跌）、--flat，以及線條用的 --line1..--line4。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from html import escape

import pandas as pd

W = 960
PAD_L, PAD_R, PAD_T, PAD_B = 56, 12, 12, 24

MA_STYLES = {"MA5": "--line1", "MA20": "--line2", "MA60": "--line3", "MA120": "--line4"}


def _isnum(v) -> bool:
    return v is not None and not (isinstance(v, float) and math.isnan(v)) and not pd.isna(v)


class Frame:
    """一張圖的座標換算。"""

    def __init__(self, n: int, lo: float, hi: float, height: int) -> None:
        if hi == lo:
            hi, lo = hi + 1, lo - 1
        self.n, self.lo, self.hi, self.h = n, lo, hi, height
        self.step = (W - PAD_L - PAD_R) / max(n, 1)

    def x(self, i: int) -> float:
        return PAD_L + self.step * (i + 0.5)

    def y(self, v: float) -> float:
        return PAD_T + (self.hi - v) / (self.hi - self.lo) * (self.h - PAD_T - PAD_B)


def _svg(height: int, body: list[str], label: str) -> str:
    return (
        f'<svg class="chart" viewBox="0 0 {W} {height}" role="img" aria-label="{escape(label)}" '
        f'xmlns="http://www.w3.org/2000/svg">' + "".join(body) + "</svg>"
    )


def _axis(f: Frame, ticks: Sequence[float], fmt: str = "{:,.2f}") -> list[str]:
    out = []
    for t in ticks:
        y = f.y(t)
        out.append(f'<line class="grid" x1="{PAD_L}" x2="{W - PAD_R}" y1="{y:.1f}" y2="{y:.1f}"/>')
        out.append(f'<text class="tick" x="{PAD_L - 6}" y="{y + 4:.1f}" text-anchor="end">{fmt.format(t)}</text>')
    return out


def _date_labels(f: Frame, dates: Sequence, every: int) -> list[str]:
    out = []
    for i in range(0, len(dates), every):
        out.append(f'<text class="tick" x="{f.x(i):.1f}" y="{f.h - 6}" text-anchor="middle">{escape(str(dates[i])[5:])}</text>')
    return out


def _nice_ticks(lo: float, hi: float, count: int = 4) -> list[float]:
    span = hi - lo or 1
    return [lo + span * i / count for i in range(count + 1)]


def _polyline(f: Frame, values: Sequence, var: str, cls: str = "series") -> str:
    """缺值處斷開，畫成多段。"""
    parts, cur = [], []
    for i, v in enumerate(values):
        if _isnum(v):
            cur.append(f"{f.x(i):.1f},{f.y(float(v)):.1f}")
        elif cur:
            parts.append(cur)
            cur = []
    if cur:
        parts.append(cur)
    return "".join(
        f'<polyline class="{cls}" fill="none" style="stroke:var({var})" points="{" ".join(p)}"/>' for p in parts if len(p) > 1
    )


def direction(open_: float, close: float) -> str:
    if close > open_:
        return "up"
    if close < open_:
        return "down"
    return "flat"


def candles(df: pd.DataFrame, markers: dict | None = None) -> str:
    """K 線（紅漲綠跌）與 MA5／MA20／MA60／MA120 疊圖。markers：{日期: 原因}，在該日上方加標記。"""
    markers = markers or {}
    h = 360
    cols = [c for c in MA_STYLES if c in df]
    values = pd.concat([df["high"], df["low"], *[df[c] for c in cols]]).dropna()
    f = Frame(len(df), float(values.min()), float(values.max()), h)
    body = _axis(f, _nice_ticks(f.lo, f.hi))
    bw = max(f.step * 0.6, 1)
    for i, r in enumerate(df.itertuples()):
        cls = direction(r.open, r.close)
        x = f.x(i)
        top, bot = f.y(max(r.open, r.close)), f.y(min(r.open, r.close))
        body.append(
            f'<g class="candle {cls}"><title>{r.date} 開 {r.open:,.2f} 高 {r.high:,.2f} 低 {r.low:,.2f} 收 {r.close:,.2f}</title>'
            f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{f.y(r.high):.1f}" y2="{f.y(r.low):.1f}"/>'
            f'<rect x="{x - bw / 2:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{max(bot - top, 1):.1f}"/></g>'
        )
        if r.date in markers:
            y = f.y(r.high) - 6
            body.append(
                f'<g class="marker"><title>{r.date} {escape(markers[r.date])}</title>'
                f'<path d="M{x - 4:.1f},{y - 6:.1f} L{x + 4:.1f},{y - 6:.1f} L{x:.1f},{y:.1f} Z"/></g>'
            )
    for c in cols:
        body.append(_polyline(f, list(df[c]), MA_STYLES[c], cls=f"series ma {c}"))
    body += _date_labels(f, list(df["date"]), 20)
    return _svg(h, body, "K 線與均線")


def volume_bars(df: pd.DataFrame) -> str:
    h = 140
    vol = df["volume"].astype(float) / 1000  # 張
    f = Frame(len(df), 0, float(vol.max()), h)
    body = _axis(f, _nice_ticks(0, f.hi, 2), "{:,.0f}")
    bw = max(f.step * 0.6, 1)
    for i, (r, v) in enumerate(zip(df.itertuples(), vol)):
        cls = direction(r.open, r.close)
        y = f.y(v)
        body.append(
            f'<rect class="bar {cls}" x="{f.x(i) - bw / 2:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{f.y(0) - y:.1f}">'
            f"<title>{r.date} {v:,.0f} 張</title></rect>"
        )
    body += _date_labels(f, list(df["date"]), 20)
    return _svg(h, body, "成交量（張）")


def lines(dates: Sequence, series: dict[str, tuple[Sequence, str]], lo: float, hi: float, label: str, every: int = 20) -> str:
    """固定範圍的折線圖（KD、RSI 用 0～100）。series：{名稱: (數值, CSS 變數)}。"""
    h = 160
    f = Frame(len(dates), lo, hi, h)
    body = _axis(f, [lo, (lo + hi) / 2, hi], "{:,.0f}")
    for name, (values, var) in series.items():
        body.append(_polyline(f, list(values), var, cls=f"series {name}"))
    body += _date_labels(f, list(dates), every)
    return _svg(h, body, label)


def macd_chart(df: pd.DataFrame) -> str:
    h = 180
    vals = pd.concat([df["DIF"], df["DEA"], df["OSC"]]).dropna()
    lo, hi = (float(vals.min()), float(vals.max())) if not vals.empty else (-1.0, 1.0)
    lo, hi = min(lo, 0), max(hi, 0)
    f = Frame(len(df), lo, hi, h)
    body = _axis(f, [lo, 0, hi])
    bw = max(f.step * 0.6, 1)
    for i, v in enumerate(df["OSC"]):
        if not _isnum(v):
            continue
        cls = "up" if v > 0 else "down" if v < 0 else "flat"
        y0, y1 = f.y(0), f.y(float(v))
        body.append(f'<rect class="bar {cls}" x="{f.x(i) - bw / 2:.1f}" y="{min(y0, y1):.1f}" width="{bw:.1f}" height="{abs(y1 - y0):.1f}"/>')
    body.append(_polyline(f, list(df["DIF"]), "--line1", "series DIF"))
    body.append(_polyline(f, list(df["DEA"]), "--line2", "series DEA"))
    body += _date_labels(f, list(df["date"]), 20)
    return _svg(h, body, "MACD")


def revenue_bars(labels: Sequence[str], values: Sequence[float]) -> str:
    """月營收長條（億元），依時間由舊到新。"""
    h = 200
    f = Frame(len(values), 0, max(values) if values else 1, h)
    body = _axis(f, _nice_ticks(0, f.hi, 2), "{:,.0f}")
    bw = max(f.step * 0.6, 1)
    for i, (lab, v) in enumerate(zip(labels, values)):
        y = f.y(v)
        body.append(
            f'<rect class="bar neutral" x="{f.x(i) - bw / 2:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{f.y(0) - y:.1f}">'
            f"<title>{escape(lab)} {v:,.2f} 億元</title></rect>"
        )
    for i in range(0, len(labels), 3):
        body.append(f'<text class="tick" x="{f.x(i):.1f}" y="{h - 6}" text-anchor="middle">{escape(labels[i])}</text>')
    return _svg(h, body, "月營收（億元）")
