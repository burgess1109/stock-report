from datetime import date

import pytest

from stock_report.data.twse import UnsupportedCodeError
from twse_helpers import FakeTwse, at, make_client


def test_listed_code_returns_name_and_industry(tmp_path):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    c = client.company("2330")
    assert c.name == "台積電"
    assert c.industry == "半導體業"
    assert c.listed_date == date(1994, 9, 5)


@pytest.mark.parametrize("code", ["6488", "0050", "9999"])  # 上櫃、ETF、不存在
def test_unlisted_codes_rejected_without_stock_requests(tmp_path, code):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    with pytest.raises(UnsupportedCodeError, match="上市公司清單"):
        client.company(code)
    assert fake.stock_day_months() == []


def test_listing_cached_for_the_day(tmp_path):
    fake = FakeTwse()
    client, _, clock = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    client.company("2330")
    client.company("2408")
    assert len(fake.requests) == 1
    clock.dt = at(2026, 12, 5, 0, 1)
    client.company("2330")
    assert len(fake.requests) == 2


def test_shares_issued_and_industry_code(tmp_path):
    fake = FakeTwse()
    client, _, _ = make_client(tmp_path, fake, at(2026, 12, 4, 20))
    c = client.company("2408")
    assert c.shares_issued == 3_450_205_894
    assert c.as_of == date(2026, 12, 4)
    assert c.industry_code == "24" and not c.is_financial
    assert client.company("2881").is_financial
    assert len(fake.requests) == 1  # 不另外發出請求


@pytest.mark.parametrize("raw", ["", "  ", "N/A", None, "0"])
def test_shares_missing_is_none(raw):
    from stock_report.data.twse import _parse_listing

    row = {"公司代號": "9999", "公司簡稱": "測試", "產業別": "24", "上市日期": "", "出表日期": "1151204",
           "已發行普通股數或TDR原股發行股數": raw}
    assert _parse_listing([row])["9999"].shares_issued is None


def test_shares_with_commas():
    from stock_report.data.twse import _parse_listing

    row = {"公司代號": "9999", "已發行普通股數或TDR原股發行股數": "3,450,205,894"}
    assert _parse_listing([row])["9999"].shares_issued == 3_450_205_894
