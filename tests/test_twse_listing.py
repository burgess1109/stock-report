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
