"""數值工具。"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd


def to_float(v: Any) -> float | None:
    """轉成 float；None、NaN、pandas NA 與無法轉換的值一律回傳 None（缺值）。"""
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f
