"""日期工具。"""

from __future__ import annotations

from datetime import date


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    """(年, 月) 加減 delta 個月；delta 為負數表示往前。"""
    y, m = divmod(year * 12 + month - 1 + delta, 12)
    return y, m + 1


def years_before(d: date, years: int) -> date:
    """往前 years 年；2 月 29 日遇到非閏年時改為 2 月 28 日。"""
    try:
        return d.replace(year=d.year - years)
    except ValueError:
        return d.replace(year=d.year - years, day=28)
