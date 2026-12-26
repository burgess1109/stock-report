"""篩選設定檔：讀取與檢查 screen.toml。規則見 openspec/specs/stock-screener/spec.md「篩選設定檔」「設定檔的檢查」。

設定檔在發出任何請求之前讀取；不合法時拋出 ConfigError，由命令列以結束碼 2 結束。
"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from stock_report.data.twse import INDUSTRIES

DEFAULT_PATH = Path("screen.toml")
DEFAULT_TOP = 10
MAX_TOP = 20
FINANCE = "金融保險業"

# 表格 → 設定名稱 → ScreenConfig 欄位
SCHEMA: dict[str, dict[str, str]] = {
    "report": {"top": "top"},
    "price": {"min": "price_min", "max": "price_max"},
    "per": {"max": "per_max"},
    "dividend_yield": {"min": "yield_min"},
    "industry": {"only": "industry_only", "exclude": "industry_exclude"},
}
# 報告與執行摘要的顯示順序：(設定名稱, 欄位, 單位)
ITEMS: tuple[tuple[str, str, str], ...] = (
    ("report.top", "top", "名"),
    ("price.min", "price_min", "元"),
    ("price.max", "price_max", "元"),
    ("per.max", "per_max", "倍"),
    ("dividend_yield.min", "yield_min", "%"),
    ("industry.only", "industry_only", ""),
    ("industry.exclude", "industry_exclude", ""),
)


class ConfigError(ValueError):
    """設定檔不存在或不合法；訊息指出設定名稱與合法範圍。"""


@dataclass(frozen=True)
class ScreenConfig:
    top: int = DEFAULT_TOP
    price_min: float | None = None
    price_max: float | None = None
    per_max: float | None = None
    yield_min: float | None = None
    industry_only: tuple[str, ...] | None = None
    industry_exclude: tuple[str, ...] | None = None
    path: str | None = None  # 照使用者或預設的寫法，不轉成絕對路徑
    explicit: frozenset[str] = field(default_factory=frozenset)  # 設定檔中有設定的項目，例如 "price.max"

    @property
    def has_price(self) -> bool:
        return self.price_min is not None or self.price_max is not None

    def value(self, attr: str) -> Any:
        return getattr(self, attr)

    def as_dict(self) -> dict[str, Any]:
        """facts.json 的 config：設定檔路徑與每個項目實際使用的值，未設定為 None。"""
        out: dict[str, Any] = {"path": self.path}
        for _, attr, _ in ITEMS:
            v = getattr(self, attr)
            out[attr] = list(v) if isinstance(v, tuple) else v
        return out


def industry_names() -> list[str]:
    """設定檔可用的產業別名稱：產業別對照表中，不含不在篩選範圍的金融保險業。"""
    return [v for v in INDUSTRIES.values() if v != FINANCE]


def load(path: Path | None = None) -> ScreenConfig:
    """path 為 None 時讀取預設的 screen.toml，不存在則全部用預設值；指定的檔案不存在時為錯誤。"""
    target = path if path is not None else DEFAULT_PATH
    if not target.exists():
        if path is not None:
            raise ConfigError(f"找不到設定檔：{path}")
        return ScreenConfig()
    try:
        raw = tomllib.loads(target.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"設定檔 {target} 不是合法的 TOML：{exc}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"無法讀取設定檔 {target}：{exc}") from exc
    return parse(raw, str(target))


def parse(raw: dict[str, Any], path: str | None) -> ScreenConfig:
    values: dict[str, Any] = {}
    explicit: set[str] = set()
    for table, body in raw.items():
        if table not in SCHEMA:
            raise ConfigError(f"未知的設定「{table}」；可用的表格：{'、'.join(SCHEMA)}")
        if not isinstance(body, dict):
            raise ConfigError(f"「{table}」必須是表格，例如 [{table}]")
        for key, v in body.items():
            if key not in SCHEMA[table]:
                raise ConfigError(f"未知的設定「{table}.{key}」；[{table}] 可用的設定：{'、'.join(SCHEMA[table])}")
            name = f"{table}.{key}"
            values[SCHEMA[table][key]] = _check(name, v)
            explicit.add(name)

    lo, hi = values.get("price_min"), values.get("price_max")
    if lo is not None and hi is not None and lo > hi:
        raise ConfigError(f"price.min 不得大於 price.max：{format_number(lo)} > {format_number(hi)}")
    if "industry_only" in values and "industry_exclude" in values:
        raise ConfigError("industry.only 與 industry.exclude 只能擇一")
    return ScreenConfig(**values, path=path, explicit=frozenset(explicit))


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)  # bool 是 int 的子類別，不算數字


def _check(name: str, v: Any) -> Any:
    if name == "report.top":
        if not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= MAX_TOP):
            raise ConfigError(f"report.top 必須是 1～{MAX_TOP} 的整數：{v!r}")
        return v
    if name in ("industry.only", "industry.exclude"):
        return _check_industries(name, v)
    if not _is_number(v) or not math.isfinite(v) or v <= 0:  # TOML 接受 nan、inf，要明確排除
        raise ConfigError(f"{name} 必須是大於 0 的數字：{v!r}")
    return float(v)


def _check_industries(name: str, v: Any) -> tuple[str, ...]:
    if not isinstance(v, list) or not v:
        raise ConfigError(f"{name} 必須是非空的產業別名稱清單，例如 [\"半導體業\"]")
    names = industry_names()
    for item in v:
        if not isinstance(item, str):
            raise ConfigError(f"{name} 的每一項必須是產業別名稱（字串）：{item!r}")
        if item == FINANCE:
            raise ConfigError(f"{name}：{FINANCE}不在篩選範圍（本篩選的條件不適用於金融保險業）")
        if item not in names:
            raise ConfigError(f"{name}：「{item}」不是產業別名稱；可用的名稱：{'、'.join(names)}")
    return tuple(dict.fromkeys(v))


def format_number(v: float) -> str:
    """設定值的完整精度文字：整數不帶小數點，其他取 repr 的有效位數以定點表示，不四捨五入、不用指數表示。"""
    f = float(v)
    return str(int(f)) if f.is_integer() else format(Decimal(repr(f)), "f")


def format_value(v: Any) -> str:
    """執行摘要與報告共用：清單以「、」連接，數字用完整精度。"""
    if isinstance(v, tuple):
        return "、".join(v)
    if isinstance(v, float):
        return format_number(v)
    return str(v)


def display(cfg: ScreenConfig, attr: str, unit: str) -> str:
    """設定值的顯示文字；未設定為「不限」。"""
    v = getattr(cfg, attr)
    if v is None:
        return "不限"
    if isinstance(v, tuple):
        return format_value(v)
    return f"{format_value(v)} {unit}".strip()
