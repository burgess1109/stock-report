"""技術指標與客觀參考價位。公式與參數見 openspec/specs/technical-indicators/spec.md。

輸入為正規化後的日成交 DataFrame（欄位 date/open/high/low/close/volume/change/not_comparable/...）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd

from stock_report.config import TAIPEI

MA_PERIODS = (5, 20, 60, 120, 240)
RSI_PERIODS = (6, 12)


def prepare(frame: pd.DataFrame) -> pd.DataFrame:
    """排除收盤價缺值（無成交）的交易日，依日期由舊到新排序，數值欄轉為 float。"""
    out = frame[frame["close"].notna()].sort_values("date").reset_index(drop=True).copy()
    for col in ("open", "high", "low", "close", "change"):
        if col in out:
            out[col] = out[col].astype("float64")
    if "volume" in out:
        out["volume"] = out["volume"].astype("float64")
    return out


def change_pct(frame: pd.DataFrame) -> pd.Series:
    """漲跌幅(%) = 漲跌 ÷ (收盤價 − 漲跌) × 100；不比價日為缺值。"""
    change = frame["change"].astype("float64")
    pct = change / (frame["close"].astype("float64") - change) * 100
    if "not_comparable" in frame:
        pct = pct.mask(frame["not_comparable"].astype(bool))
    return pct.round(2)


def sma(close: pd.Series, n: int) -> pd.Series:
    return close.rolling(n, min_periods=n).mean()


def kd(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 9) -> pd.DataFrame:
    """KD(9,3,3)：K、D 平滑權重 1/3，第一個 RSV 有值時以 50 起算；H9 = L9 時 RSV = 50。"""
    hn = high.rolling(n, min_periods=n).max()
    ln = low.rolling(n, min_periods=n).min()
    k_out = np.full(len(close), np.nan)
    d_out = np.full(len(close), np.nan)
    k_prev = d_prev = 50.0
    for i in range(len(close)):
        if np.isnan(hn.iloc[i]):
            continue
        span = hn.iloc[i] - ln.iloc[i]
        rsv = 50.0 if span == 0 else (close.iloc[i] - ln.iloc[i]) / span * 100
        k_prev = 2 / 3 * k_prev + 1 / 3 * rsv
        d_prev = 2 / 3 * d_prev + 1 / 3 * k_prev
        k_out[i], d_out[i] = k_prev, d_prev
    return pd.DataFrame({"K": k_out, "D": d_out}, index=close.index)


def ema(series: pd.Series, n: int) -> pd.Series:
    """EMA，α = 2/(n+1)；第一個值為序列前 n 個有效值的簡單平均。"""
    values = series.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    valid = np.flatnonzero(~np.isnan(values))
    if len(valid) < n:
        return pd.Series(out, index=series.index)
    start = valid[0]
    seed = start + n - 1
    out[seed] = values[start : seed + 1].mean()
    alpha = 2 / (n + 1)
    for i in range(seed + 1, len(values)):
        out[i] = out[i - 1] + alpha * (values[i] - out[i - 1])
    return pd.Series(out, index=series.index)


def macd(close: pd.Series, short: int = 12, long: int = 26, signal: int = 9) -> pd.DataFrame:
    dif = ema(close, short) - ema(close, long)
    dea = ema(dif, signal)
    return pd.DataFrame({"DIF": dif, "DEA": dea, "OSC": dif - dea}, index=close.index)


def rsi(close: pd.Series, n: int) -> pd.Series:
    """Wilder RSI：第一組 AU/AD 為前 n 個 U/D 的簡單平均；AU、AD 都為 0 時為 50。"""
    c = close.to_numpy(dtype=float)
    out = np.full(len(c), np.nan)
    if len(c) < n + 1:
        return pd.Series(out, index=close.index)
    diff = np.diff(c)
    up, down = np.maximum(diff, 0), np.maximum(-diff, 0)
    au, ad = up[:n].mean(), down[:n].mean()
    for i in range(n, len(c)):
        if i > n:
            au = (au * (n - 1) + up[i - 1]) / n
            ad = (ad * (n - 1) + down[i - 1]) / n
        out[i] = 50.0 if au + ad == 0 else au / (au + ad) * 100
    return pd.Series(out, index=close.index)


def weekly_bars(frame: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """把同一週（星期一至星期日）的交易日合成週 K。

    最後一週若執行當下還沒到該週星期五 14:30，標示為未完成。
    """
    df = frame.copy()
    df["week"] = df["date"].map(lambda d: d - timedelta(days=d.weekday()))
    grouped = df.groupby("week", sort=True)
    bars = pd.DataFrame(
        {
            "open": grouped["open"].first(),
            "high": grouped["high"].max(),
            "low": grouped["low"].min(),
            "close": grouped["close"].last(),
            "volume": grouped["volume"].sum(),
            "first_date": grouped["date"].first(),
            "last_date": grouped["date"].last(),
        }
    ).reset_index()
    bars["incomplete"] = False
    if not bars.empty:
        friday = bars["week"].iloc[-1] + timedelta(days=4)
        cutoff = datetime.combine(friday, time(14, 30), tzinfo=TAIPEI)
        bars.loc[bars.index[-1], "incomplete"] = now < cutoff
    return bars


@dataclass
class HighLow:
    days: int
    actual_days: int
    high: float
    high_date: date
    low: float
    low_date: date


def high_low(frame: pd.DataFrame, n: int) -> HighLow | None:
    """最近 n 個交易日的最高價與最低價；同值取最近一次的日期。"""
    if frame.empty:
        return None
    window = frame.tail(n)
    rev = window.iloc[::-1]
    hi_i = rev["high"].idxmax()
    lo_i = rev["low"].idxmin()
    return HighLow(
        days=n,
        actual_days=len(window),
        high=float(window.loc[hi_i, "high"]),
        high_date=window.loc[hi_i, "date"],
        low=float(window.loc[lo_i, "low"]),
        low_date=window.loc[lo_i, "date"],
    )


def bias(close: float, ma: float | None) -> float | None:
    """乖離(%) = (C − MA) ÷ MA × 100。"""
    if ma is None or pd.isna(ma) or ma == 0:
        return None
    return round((close - ma) / ma * 100, 2)


@dataclass
class VolumeProfile:
    days: int
    bins: pd.DataFrame  # 欄位 low/high/volume
    top: pd.DataFrame  # 成交量最大的前 3 個區間


def volume_profile(frame: pd.DataFrame, n: int = 120, bins: int = 20) -> VolumeProfile | None:
    """最近 n 個交易日，價格區間等分 bins 格；每日成交量依 [最低, 最高] 與各格重疊長度按比例分配。"""
    window = frame.tail(n)
    window = window[window["volume"].notna()]
    if window.empty:
        return None
    lo, hi = float(window["low"].min()), float(window["high"].max())
    width = (hi - lo) / bins
    edges = [lo + width * i for i in range(bins)] + [hi]
    vol = np.zeros(bins)
    for low, high, v in zip(window["low"], window["high"], window["volume"]):
        if high == low or width == 0:
            idx = bins - 1 if width == 0 else min(int((low - lo) / width), bins - 1)
            vol[idx] += v
            continue
        for b in range(bins):
            overlap = min(high, edges[b + 1]) - max(low, edges[b])
            if overlap > 0:
                vol[b] += v * overlap / (high - low)
    table = pd.DataFrame({"low": edges[:-1], "high": edges[1:], "volume": vol})
    top = table.sort_values("volume", ascending=False).head(3)
    return VolumeProfile(days=len(window), bins=table, top=top)


def daily_indicators(frame: pd.DataFrame) -> pd.DataFrame:
    """在 prepare 後的日成交上加上所有日指標欄位。"""
    out = frame.copy()
    out["change_pct"] = change_pct(out)
    for n in MA_PERIODS:
        out[f"MA{n}"] = sma(out["close"], n)
    out[["K", "D"]] = kd(out["high"], out["low"], out["close"])
    out[["DIF", "DEA", "OSC"]] = macd(out["close"])
    for n in RSI_PERIODS:
        out[f"RSI{n}"] = rsi(out["close"], n)
    return out


def weekly_indicators(frame: pd.DataFrame, now: datetime) -> pd.DataFrame:
    bars = weekly_bars(frame, now)
    bars[["K", "D"]] = kd(bars["high"], bars["low"], bars["close"])
    return bars
