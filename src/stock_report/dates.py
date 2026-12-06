"""日期工具。"""

from __future__ import annotations


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    """(年, 月) 加減 delta 個月；delta 為負數表示往前。"""
    y, m = divmod(year * 12 + month - 1 + delta, 12)
    return y, m + 1
