import re

import pytest

from finmind_helpers import FakeFinMind, error
from report_helpers import sample_input, sample_prices
from stock_report.data.finmind import INSTITUTIONAL, PER
from stock_report.report.builder import DISCLAIMER, build_context, render

SECTIONS = ["title", "basic", "price", "reference", "institutional", "margin", "revenue", "valuation", "dividend", "appendix"]


@pytest.fixture(scope="module")
def html() -> str:
    return render(build_context(sample_input()))


def section(html: str, name: str) -> str:
    m = re.search(rf'<section data-section="{name}">(.*?)</section>', html, re.S)
    assert m, name
    return m.group(1)


def test_sections_in_order(html):
    found = re.findall(r'<section data-section="([a-z]+)">', html)
    assert found == SECTIONS


@pytest.mark.parametrize("name", SECTIONS[1:9])
def test_each_data_section_has_source_line(html, name):
    assert 'class="src">來源：' in section(html, name)


def test_institutional_source_and_date(html):
    s = section(html, "institutional")
    assert "來源：FinMind TaiwanStockInstitutionalInvestorsBuySell，資料日期：2026-12-04" in s


def test_estimate_label_and_formula(html):
    s = section(html, "institutional")
    assert '<span class="est"' in s and "推估" in s
    assert "買賣超金額 ≈ 買賣超股數 × 當日收盤價" in s


def test_appendix_formulas(html):
    s = section(html, "appendix")
    for text in ("RSV 期間為 9 週", "最近 9 日", "1/3", "EMA12", "EMA26", "EMA9", "RSI(6)、RSI(12)", "週 K 合成"):
        assert text in s


def test_disclaimer_at_top_and_bottom(html):
    assert html.count(DISCLAIMER) == 2
    assert DISCLAIMER in section(html, "title")
    assert DISCLAIMER in section(html, "appendix")


def test_unadjusted_price_note_and_markers(html):
    s = section(html, "price")
    assert "價格未經除權息還原" in s
    assert "MA240" in s  # 表格中有 MA240


def test_permission_section_rendering():
    fake = FakeFinMind()
    fake.override[PER] = error("error_permission.json")
    html = render(build_context(sample_input(fake)))
    s = section(html, "valuation")
    assert "無法取得：FinMind 方案權限不足" in s
    assert "原始訊息：Your level is" in s
    assert "<table>" not in s


def test_quota_section_keeps_heading():
    fake = FakeFinMind()
    fake.override[INSTITUTIONAL] = error("error_quota_synthetic.json")
    html = render(build_context(sample_input(fake)))
    s = section(html, "institutional")
    assert "<h2>三大法人</h2>" in s
    assert "無法取得：FinMind 請求額度已用完" in s


def test_insufficient_ma_data_shows_dash_with_reason():
    prices = sample_prices().tail(40).reset_index(drop=True)
    html = render(build_context(sample_input(prices=prices)))
    s = section(html, "price")
    assert "<td>MA60</td><td>—</td>" in s
    assert "資料不足 60 個交易日" in s


def test_not_comparable_base_day_shows_dash():
    prices = sample_prices()
    prices.loc[prices.index[-1], ["not_comparable", "change"]] = [True, None]
    html = render(build_context(sample_input(prices=prices)))
    s = section(html, "basic")
    assert "不比價" in s
    assert "0.00%" not in s


def test_stale_note_from_flag_not_text():
    from report_helpers import price_result

    inp = sample_input()
    inp.finmind[PER].meta.stale_reason = "連線失敗：ConnectError"
    inp.prices.meta.stale_reason = "HTTP 429"
    html = render(build_context(inp))
    assert '<p class="note stale">成功（使用過期快取' in section(html, "valuation")
    assert "日成交成功（使用過期快取" in section(html, "price")


def test_revenue_source_shows_revenue_month_label():
    s = section(render(build_context(sample_input())), "revenue")
    assert "資料日期：2026-10（營收所屬月份）" in s
