"""籌碼面衍生數值。公式見 openspec/specs/chip-metrics/spec.md。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import pandas as pd

CATEGORIES = {
    "外資": ("Foreign_Investor", "Foreign_Dealer_Self"),
    "投信": ("Investment_Trust",),
    "自營商": ("Dealer_self", "Dealer_Hedging", "Dealer"),
}
GROUPS = ("外資", "投信", "自營商", "合計")
_KNOWN = {n for names in CATEGORIES.values() for n in names}
_DEALER_SPLIT = {"Dealer_self", "Dealer_Hedging"}

AMOUNT_FORMULA = "買賣超金額 ≈ 買賣超股數 × 當日收盤價"


def to_lots(shares: float) -> int:
    """股數換算張數，四捨五入到整數（正負對稱）。"""
    sign = -1 if shares < 0 else 1
    return sign * math.floor(abs(shares) / 1000 + 0.5)


@dataclass
class Institutional:
    daily: pd.DataFrame  # 欄位 date、外資、投信、自營商、合計（買賣超股數）
    unknown_names: list[str]


def classify(frame: pd.DataFrame) -> Institutional:
    """依法人別歸成三類；同日有拆分項時忽略 Dealer 總數；未知法人別不併入。"""
    df = frame.copy()
    df["net"] = (df["buy"] - df["sell"]).astype("float64")
    unknown = sorted(set(df["name"]) - _KNOWN)
    rows = []
    for d, g in df.groupby("date", sort=True):
        names = set(g["name"])
        row = {"date": d}
        for cat, members in CATEGORIES.items():
            use = set(members)
            if cat == "自營商" and names & _DEALER_SPLIT:
                use.discard("Dealer")
            row[cat] = g.loc[g["name"].isin(use), "net"].sum()
        row["合計"] = row["外資"] + row["投信"] + row["自營商"]
        rows.append(row)
    daily = pd.DataFrame(rows, columns=["date", *GROUPS])
    return Institutional(daily=daily, unknown_names=unknown)


def with_amounts(daily: pd.DataFrame, prices: pd.DataFrame) -> pd.DataFrame:
    """加上各類推估金額欄位（<類別>_金額）；以同一交易日的收盤價計算，收盤價缺值時為缺值。"""
    close = prices.set_index("date")["close"].astype("float64")
    out = daily.copy()
    out["close"] = out["date"].map(close)
    for g in GROUPS:
        out[f"{g}_金額"] = out[g] * out["close"]
    return out


@dataclass
class Cumulative:
    days: int
    actual_days: int
    lots: dict[str, int]
    amount: dict[str, float | None]


def cumulative(daily_with_amounts: pd.DataFrame, n: int) -> Cumulative:
    """最近 n 個交易日累計：先加總股數，再換算張數並四捨五入。任一日推估金額缺值時，累計金額為缺值。"""
    w = daily_with_amounts.tail(n)
    lots = {g: to_lots(w[g].sum()) for g in GROUPS}
    amount = {}
    for g in GROUPS:
        col = w[f"{g}_金額"]
        amount[g] = None if col.isna().any() else float(col.sum())
    return Cumulative(days=n, actual_days=len(w), lots=lots, amount=amount)


def streak(net: pd.Series) -> int:
    """從最新交易日往前數的連續同方向天數：正為連買、負為連賣、最新日為 0 則回傳 0。"""
    values = list(net)[::-1]
    if not values or values[0] == 0:
        return 0
    sign = 1 if values[0] > 0 else -1
    count = 0
    for v in values:
        if v * sign > 0:
            count += 1
        else:
            break
    return sign * count


def margin_table(frame: pd.DataFrame) -> pd.DataFrame:
    """融資融券每日明細：增減一律以今日餘額相減；融資使用率與券資比四捨五入到小數 2 位。"""
    df = frame.sort_values("date").reset_index(drop=True).copy()
    for col in ("margin_balance", "short_balance", "margin_limit"):
        df[col] = df[col].astype("float64")
    df["margin_change"] = df["margin_balance"].diff()
    df["short_change"] = df["short_balance"].diff()
    limit = df["margin_limit"].where(df["margin_limit"] > 0)
    df["margin_usage"] = (df["margin_balance"] / limit * 100).round(2)
    bal = df["margin_balance"].where(df["margin_balance"] > 0)
    df["short_margin_ratio"] = (df["short_balance"] / bal * 100).round(2)
    return df


@dataclass
class MarginChange:
    days: int
    actual_days: int
    margin: float | None
    short: float | None


def margin_change(table: pd.DataFrame, n: int) -> MarginChange:
    """N 日餘額變化 = 餘額(t) − 餘額(t−N)。資料不足 N+1 日時，以最早一日為基準並標註實際天數。"""
    if table.empty:
        return MarginChange(n, 0, None, None)
    base = table.iloc[max(len(table) - 1 - n, 0)]
    last = table.iloc[-1]
    actual = min(n, len(table) - 1)
    return MarginChange(
        days=n,
        actual_days=actual,
        margin=float(last["margin_balance"] - base["margin_balance"]),
        short=float(last["short_balance"] - base["short_balance"]),
    )


# ---- 外資持股 ----

FOREIGN_ESTIMATE_FORMULA = "外資持股比例推估值 = 外資持股股數 ÷ 已發行普通股數（證交所上市公司清單）× 100"
SBL_SHARE_FORMULA = "借券賣出占已發行股數 = 借券賣出餘額股數 ÷ 已發行普通股數（證交所上市公司清單）× 100"


@dataclass
class ForeignHolding:
    date: date
    ratio: float | None  # 來源值（ForeignInvestmentSharesRatio）
    shares: int | None
    declare_date: date | None  # 發行股數申報日
    estimated_ratio: float | None  # 推估值
    shares_issued: int | None
    shares_as_of: date | None


def foreign_holding(frame: pd.DataFrame, shares_issued: int | None, shares_as_of: date | None) -> ForeignHolding | None:
    """最新一筆外資持股：來源值與以已發行普通股數重算的推估值並列。"""
    if frame.empty:
        return None
    last = frame.sort_values("date").iloc[-1]
    shares = None if pd.isna(last["ForeignInvestmentShares"]) else int(last["ForeignInvestmentShares"])
    estimated = None
    if shares is not None and shares_issued:
        estimated = round(shares / shares_issued * 100, 2)
    return ForeignHolding(
        date=last["date"],
        ratio=None if pd.isna(last["ForeignInvestmentSharesRatio"]) else float(last["ForeignInvestmentSharesRatio"]),
        shares=shares,
        declare_date=last["RecentlyDeclareDate"],
        estimated_ratio=estimated,
        shares_issued=shares_issued,
        shares_as_of=shares_as_of,
    )


# ---- 借券賣出 ----


def sbl_table(frame: pd.DataFrame) -> pd.DataFrame:
    """借券賣出每日明細：日增減以序列中前一筆的餘額相減（股），再換算張數。"""
    df = frame.sort_values("date").reset_index(drop=True).copy()
    df["sbl_balance"] = df["sbl_balance"].astype("float64")
    df["short_balance"] = df["short_balance"].astype("float64")
    df["sbl_change"] = df["sbl_balance"].diff()
    df["sbl_lots"] = df["sbl_balance"].map(lambda v: None if pd.isna(v) else to_lots(v))
    df["sbl_change_lots"] = df["sbl_change"].map(lambda v: None if pd.isna(v) else to_lots(v))
    return df


@dataclass
class SblChange:
    days: int
    actual_days: int
    lots: int | None


def sbl_change(table: pd.DataFrame, n: int) -> SblChange:
    """N 日變化 = 餘額(t) − 餘額(t−N)（股），再換算張數；資料不足時以最早一筆為基準並標註實際天數。"""
    if table.empty:
        return SblChange(n, 0, None)
    base = table.iloc[max(len(table) - 1 - n, 0)]
    diff = table.iloc[-1]["sbl_balance"] - base["sbl_balance"]
    return SblChange(n, min(n, len(table) - 1), None if pd.isna(diff) else to_lots(diff))


@dataclass
class SblRelative:
    date: date
    share_of_issued: float | None  # 推估
    vs_short: float | None
    vs_short_note: str | None


def sbl_relative(table: pd.DataFrame, shares_issued: int | None) -> SblRelative | None:
    """借券賣出占已發行股數（推估）與相對融券的倍數；兩者取自同一資料集的同一日。"""
    if table.empty:
        return None
    last = table.iloc[-1]
    sbl, short = last["sbl_balance"], last["short_balance"]
    share = None if pd.isna(sbl) or not shares_issued else round(sbl / shares_issued * 100, 2)
    if pd.isna(short) or short == 0:
        vs, note = None, "無融券餘額"
    else:
        vs, note = (None if pd.isna(sbl) else round(sbl / short, 2)), None
    return SblRelative(last["date"], share, vs, note)
