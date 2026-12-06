import json
from datetime import date

import pandas as pd
import pytest

from conftest import FIXTURES
from stock_report.data.twse import (
    TwseFormatError,
    normalize_stock_day,
    parse_change,
    parse_number,
    roc_compact_to_date,
    roc_to_date,
)


def test_roc_date():
    assert roc_to_date("115/12/04") == date(2026, 12, 4)


def test_roc_compact_date():
    assert roc_compact_to_date("1151203") == date(2026, 12, 3)


def test_bad_roc_date_raises_with_original_text():
    with pytest.raises(ValueError, match="115/13/40"):
        roc_to_date("115/13/40")


def test_thousands_and_missing():
    assert parse_number("25,123,456") == 25123456
    assert parse_number("1,234.50") == 1234.5
    for missing in ("--", "---", ""):
        assert parse_number(missing) is None


def test_change_signs():
    assert parse_change("+2.50") == (2.5, False)
    assert parse_change("-31.50") == (-31.5, False)
    assert parse_change(" 0.00") == (0.0, False)


def test_not_comparable_is_missing_not_zero():
    assert parse_change("X0.00") == (None, True)


def load(name: str) -> dict:
    return json.loads((FIXTURES / "twse" / name).read_text(encoding="utf-8"))


def test_normalize_real_month_with_x():
    frame = normalize_stock_day(load("stock_day_2408_202607.json"))
    row = frame[frame["date"] == date(2026, 7, 7)].iloc[0]
    assert bool(row["not_comparable"])
    assert pd.isna(row["change"])
    assert row["close"] == 403.0
    assert row["volume"] == 81670310
    first = frame.iloc[0]
    assert first["date"] == date(2026, 7, 1) and first["change"] == -31.5 and not first["not_comparable"]


def test_note_kept():
    frame = normalize_stock_day(load("stock_day_synthetic_note.json"))
    assert frame.iloc[0]["note"] == "**"
    assert bool(frame.iloc[0]["has_note"])
    assert not frame.iloc[1]["has_note"]


def test_missing_close_is_na():
    payload = load("stock_day_2330_202611.json")
    payload["data"][0][3:7] = ["--", "--", "--", "--"]
    frame = normalize_stock_day(payload)
    assert pd.isna(frame.iloc[0]["close"])


def test_field_mismatch_lists_actual_fields():
    payload = load("stock_day_2330_202611.json")
    payload["fields"] = ["日期", "量"]
    with pytest.raises(TwseFormatError, match="實際欄位"):
        normalize_stock_day(payload)


def test_short_row_raises_format_error():
    payload = load("stock_day_2330_202611.json")
    payload["data"][0] = payload["data"][0][:8]
    with pytest.raises(TwseFormatError, match="欄位數不足"):
        normalize_stock_day(payload)
