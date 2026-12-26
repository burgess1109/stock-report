"""全市場篩選的證交所資料：BWIBBU_ALL、t187ap06_L_ci、MI_INDEX（type=ALLBUT0999）。"""

from datetime import date

import pandas as pd
import pytest

from stock_report.data.twse import DailyTurnoverError
from twse_helpers import FakeTwse, at, make_client

D1, D2 = date(2026, 12, 4), date(2026, 12, 3)


# ---- 2.1 本益比 ----


def test_valuation_all_parses_roc_date_and_values(tmp_path):
    client, _, _ = make_client(tmp_path, FakeTwse(), at(2026, 12, 7, 10))
    r = client.valuation_all()
    assert r.ok and r.meta.latest_date == D1
    row = r.frame.set_index("code").loc["2303"]
    assert row["per"] == 13.52 and row["pbr"] == 2.44


def test_valuation_all_blank_per_is_missing(tmp_path):
    fake = FakeTwse()
    fake.screen_override["bwibbu"] = [
        {"Date": "1151204", "Code": "1101", "Name": "台泥", "PEratio": "", "DividendYield": "3.24", "PBratio": "0.79"},
    ]
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    r = client.valuation_all()
    assert r.ok and pd.isna(r.frame.loc[0, "per"]) and r.frame.loc[0, "pbr"] == 0.79


def test_valuation_all_cache_expires_after_1430(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    client.valuation_all()
    clock.dt = at(2026, 12, 7, 14)
    assert client.valuation_all().meta.from_cache
    clock.dt = at(2026, 12, 7, 15)
    assert not client.valuation_all().meta.from_cache
    assert fake.paths().count("BWIBBU_ALL") == 2


def test_valuation_all_failure_returns_unavailable(tmp_path):
    fake = FakeTwse()
    fake.fail_all = True
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    r = client.valuation_all()
    assert not r.ok and "連線失敗" in r.status_text


# ---- 2.2 一般業損益表 ----


def test_income_all_period_and_value(tmp_path):
    client, _, _ = make_client(tmp_path, FakeTwse(), at(2026, 12, 7, 10))
    r = client.income_all()
    assert r.ok and r.meta.latest_date == date(2026, 9, 30)  # 115 年第 3 季 → 2026 Q3
    row = r.frame.set_index("code").loc["2303"]
    assert (row["year"], row["quarter"], row["operating_income"]) == (2026, 3, 44868934.0)


def test_income_all_cache_expires_at_midnight(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    client.income_all()
    clock.dt = at(2026, 12, 7, 23)
    client.income_all()
    clock.dt = at(2026, 12, 8, 1)
    client.income_all()
    assert fake.paths().count("t187ap06_L_ci") == 2


def test_income_all_missing_field_is_format_error(tmp_path):
    fake = FakeTwse()
    fake.screen_override["income"] = [{"年度": "115", "季別": "3", "公司代號": "1409", "收入": "1"}]
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    r = client.income_all()
    assert not r.ok and "營業利益（損失）" in r.reason
    assert not (tmp_path / "twse" / "t187ap06_L_ci" / "latest.json").exists()


# ---- 2.3 每日收盤行情 ----


def test_daily_turnover_parses_table_by_title(tmp_path):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    dv = client.daily_turnover([D2, D1])
    assert [q.url.params["date"] for q in fake.requests] == ["20261204", "20261203"]  # 由新到舊
    assert all(q.url.params["type"] == "ALLBUT0999" for q in fake.requests)
    assert dv.turnover[D1]["2330"] == 66440832805 and dv.turnover[D2]["2330"] == 58085426165
    assert dv.meta.latest_date == D1 and dv.meta.start_date == D2


def test_daily_turnover_cached_permanently_and_separate_from_sector(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    client.daily_turnover([D1])
    client.sector_closes("半導體類指數", [D1])
    assert (tmp_path / "twse" / "MI_INDEX_ALL" / "20261204.json").exists()
    assert (tmp_path / "twse" / "MI_INDEX" / "20261204.json").exists()
    fake.requests.clear()
    clock.dt = at(2027, 3, 1, 20)
    dv = client.daily_turnover([D1])
    sc = client.sector_closes("半導體類指數", [D1])
    assert fake.requests == []
    assert dv.meta.from_cache and sc.closes[D1] == 1408.71
    assert dv.turnover[D1]["2330"] == 66440832805


def test_daily_turnover_next_day_requests_only_new_date(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 3, 20))
    client.daily_turnover([D2])
    fake.requests.clear()
    clock.dt = at(2026, 12, 4, 20)
    client.daily_turnover([D2, D1])
    assert [q.url.params["date"] for q in fake.requests] == ["20261204"]


def test_daily_turnover_missing_table_is_format_error_not_cached(tmp_path):
    fake = FakeTwse()
    fake.screen_override["daily_20261204"] = {"stat": "OK", "tables": [{"title": "大盤統計資訊", "fields": [], "data": []}]}
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    with pytest.raises(DailyTurnoverError) as exc:
        client.daily_turnover([D1])
    assert exc.value.day == D1 and "每日收盤行情" in exc.value.reason
    assert not (tmp_path / "twse" / "MI_INDEX_ALL" / "20261204.json").exists()


def test_daily_turnover_no_data_not_cached(tmp_path):
    fake = FakeTwse()
    fake.screen_override["daily_20261204"] = {"stat": "很抱歉，沒有符合條件的資料!"}
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 13))
    with pytest.raises(DailyTurnoverError, match="2026-12-04"):
        client.daily_turnover([D1])
    assert not (tmp_path / "twse" / "MI_INDEX_ALL" / "20261204.json").exists()


def test_daily_turnover_stops_at_first_failure(tmp_path):
    fake = FakeTwse()
    fake.fail_dates.add("20261204")
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    with pytest.raises(DailyTurnoverError, match="2026-12-04，連線失敗"):
        client.daily_turnover([D2, D1])
    assert "20261203" not in [q.url.params["date"] for q in fake.requests]


def test_daily_turnover_zero(tmp_path):
    fake = FakeTwse()
    fake.screen_override["daily_20261204"] = {
        "stat": "OK",
        "tables": [{"title": "115年12月04日 每日收盤行情(全部)", "fields": ["證券代號", "證券名稱", "成交股數", "成交金額", "收盤價"],
                    "data": [["1101", "台泥", "0", "", "--"], ["2330", "台積電", "1,000", "2,260,000", "2,260.00"]]}],
    }
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    dv = client.daily_turnover([D1])
    assert dv.turnover[D1] == {"1101": 0, "2330": 2260000}
    assert dv.close[D1] == {"1101": None, "2330": 2260.0}


def test_daily_close_parsed_with_turnover_from_fixture(tmp_path):
    client, _, _ = make_client(tmp_path, FakeTwse(), at(2026, 12, 7, 10))
    dv = client.daily_turnover([D2, D1])
    assert dv.turnover[D1]["2302"] == 28005614 and dv.close[D1]["2302"] == 32.30
    assert dv.closes()["2302"] == (32.30, D1)
    assert set(dv.close[D1]) == set(dv.turnover[D1])


def test_daily_close_cache_format_unchanged(tmp_path):
    """快取保存原始回應：舊快取（只解析成交金額時寫入）也能取得收盤價。"""
    import json

    client, _, _ = make_client(tmp_path, FakeTwse(), at(2026, 12, 7, 10))
    client.daily_turnover([D1])
    raw = json.loads((tmp_path / "twse" / "MI_INDEX_ALL" / "20261204.json").read_text(encoding="utf-8"))
    assert "收盤價" in json.dumps(raw, ensure_ascii=False)


def _daily(rows):
    return {"stat": "OK", "tables": [{"title": "每日收盤行情(全部)", "fields": ["證券代號", "證券名稱", "成交股數", "成交金額", "收盤價"],
                                      "data": rows}]}


def test_daily_close_falls_back_to_previous_day(tmp_path):
    """spec「篩選基準日無成交」：當日收盤價為 --，改用前一日的 45.20。"""
    fake = FakeTwse()
    fake.screen_override["daily_20261204"] = _daily([["1301", "台塑", "0", "0", "--"]])
    fake.screen_override["daily_20261203"] = _daily([["1301", "台塑", "1,000", "45,200", "45.20"]])
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    dv = client.daily_turnover([D2, D1])
    assert dv.closes()["1301"] == (45.20, D2)


def test_daily_close_none_for_all_days(tmp_path):
    """spec「20 日都沒有成交」：所有日期都沒有收盤價時不列出。"""
    fake = FakeTwse()
    fake.screen_override["daily_20261204"] = _daily([["1301", "台塑", "0", "0", "--"]])
    fake.screen_override["daily_20261203"] = _daily([["1301", "台塑", "0", "0", ""]])
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    dv = client.daily_turnover([D2, D1])
    assert "1301" not in dv.closes()


def test_daily_close_missing_field_recorded_not_error(tmp_path):
    """收盤價不是必要欄位：缺少時成交金額照常取得，記錄缺少的日期，由命令列在設定了股價條件時處理。"""
    fake = FakeTwse()
    fake.screen_override["daily_20261204"] = {
        "stat": "OK",
        "tables": [{"title": "115年12月04日 每日收盤行情(全部)", "fields": ["證券代號", "證券名稱", "成交股數", "成交金額"],
                    "data": [["2330", "台積電", "1,000", "2,260,000"]]}],
    }
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    dv = client.daily_turnover([D2, D1])
    assert dv.turnover[D1] == {"2330": 2260000} and dv.close[D1] == {"2330": None}
    assert dv.close_missing == [D1]
    assert dv.closes()["2330"][1] == D2  # 缺欄位的那天沒有收盤價


def test_daily_close_unparseable_cell_is_missing(tmp_path):
    """單一格收盤價無法解析（或為 nan）時只有那一家缺值，整天的資料照常取得。"""
    fake = FakeTwse()
    fake.screen_override["daily_20261204"] = _daily([["1301", "台塑", "1,000", "45,200", "暫停"], ["1303", "南亞", "1,000", "40,000", "nan"],
                                                     ["2330", "台積電", "1,000", "2,260,000", "2,260.00"]])
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    dv = client.daily_turnover([D1])
    assert dv.close[D1] == {"1301": None, "1303": None, "2330": 2260.0}
    assert dv.turnover[D1]["1301"] == 45200 and dv.close_missing == []


def test_valuation_all_parses_dividend_yield(tmp_path):
    client, _, _ = make_client(tmp_path, FakeTwse(), at(2026, 12, 7, 10))
    r = client.valuation_all()
    row = r.frame.set_index("code").loc["2302"]
    assert row["per"] == 27.14 and row["dividend_yield"] == 1.08 and row["pbr"] == 2.82


def test_valuation_all_unparseable_or_absent_yield_is_missing(tmp_path):
    """殖利率無法解析或沒有這個鍵時只有殖利率缺值，本益比與股價淨值比照常取得。"""
    fake = FakeTwse()
    fake.screen_override["bwibbu"] = [
        {"Date": "1151204", "Code": "1101", "Name": "台泥", "PEratio": "12.00", "DividendYield": "N/A", "PBratio": "0.79"},
        {"Date": "1151204", "Code": "1102", "Name": "亞泥", "PEratio": "10.00", "PBratio": "0.90"},
        {"Date": "1151204", "Code": "1103", "Name": "嘉泥", "PEratio": "9.00", "DividendYield": "inf", "PBratio": "0.50"},
    ]
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    r = client.valuation_all()
    assert r.ok and r.frame["dividend_yield"].isna().all()
    assert list(r.frame["per"]) == [12.0, 10.0, 9.0]


def test_valuation_all_blank_dividend_yield_is_missing(tmp_path):
    fake = FakeTwse()
    fake.screen_override["bwibbu"] = [
        {"Date": "1151204", "Code": "1101", "Name": "台泥", "PEratio": "12.00", "DividendYield": "", "PBratio": "0.79"},
    ]
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    r = client.valuation_all()
    assert pd.isna(r.frame.iloc[0]["dividend_yield"])


def test_daily_turnover_missing_turnover_field_is_format_error(tmp_path):
    fake = FakeTwse()
    fake.screen_override["daily_20261204"] = {
        "stat": "OK",
        "tables": [{"title": "115年12月04日 每日收盤行情(全部)", "fields": ["證券代號", "證券名稱", "成交股數"],
                    "data": [["2330", "台積電", "1,000"]]}],
    }
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 7, 10))
    with pytest.raises(DailyTurnoverError, match="成交金額|欄位"):
        client.daily_turnover([D1])
