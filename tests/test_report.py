import re
from datetime import date

import pandas as pd

import pytest

from finmind_helpers import FakeFinMind, error
from report_helpers import sample_input, sample_prices
from stock_report.data.finmind import INSTITUTIONAL, PER
from stock_report.report.builder import DISCLAIMER, build_context, render

SECTIONS = [
    "title", "basic", "price", "reference", "market", "institutional", "foreign", "margin", "sbl", "revenue",
    "financial", "valuation", "peers", "dividend", "appendix",
]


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


@pytest.mark.parametrize("name", SECTIONS[1:14])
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



# ---- add-fundamentals-extended ----


@pytest.fixture(scope="module")
def html_2408() -> str:
    from report_helpers import NANYA

    return render(build_context(sample_input(company=NANYA)))


@pytest.fixture(scope="module")
def html_2881() -> str:
    from report_helpers import FUBON

    return render(build_context(sample_input(company=FUBON)))


def test_sbl_section(html_2408):
    s = section(html_2408, "sbl")
    assert "92,889 張" in s
    assert "48.76 倍" in s
    assert re.search(r"2\.69%<span class=\"est\"", s)
    assert "來源：FinMind TaiwanDailyShortSaleBalances，資料日期：2026-12-04" in s


def test_foreign_holding_section(html_2408):
    s = section(html_2408, "foreign")
    assert "15.97%" in s and "2026-05-12" in s
    assert re.search(r"14\.35%<span class=\"est\"", s)
    assert "已發行普通股數 3,450,205,894 股，出表日期 2026-12-04" in s


def test_financial_section_sources(html_2408):
    s = section(html_2408, "financial")
    for ds in ("TaiwanStockFinancialStatements", "TaiwanStockBalanceSheet", "TaiwanStockCashFlowsStatement"):
        assert f"來源：FinMind {ds}，資料日期：2026-09-30" in s
    assert "85.67%" in s  # 2026 Q3 毛利率
    assert "<details>" in s


def test_financial_section_cash_flow_unavailable():
    from report_helpers import NANYA
    from stock_report.data.finmind import CASH_FLOW

    fake = FakeFinMind()
    fake.override[CASH_FLOW] = (500, {"msg": "boom"})

    def boom(request):
        if request.url.params["dataset"] == CASH_FLOW:
            import httpx

            raise httpx.ConnectError("x", request=request)
        return FakeFinMind.handler(fake, request)

    fake.handler = boom
    html = render(build_context(sample_input(fake, company=NANYA)))
    s = section(html, "financial")
    assert "現金流量表無法取得：連線失敗" in s
    assert "無法取得：連線失敗" in s.split("營業現金流（億元）")[1][:80]
    assert "85.67%" in s  # 損益表照常
    assert "<h2>估值</h2>" in section(html, "valuation")


def test_financial_not_applicable_vs_dash(html_2881):
    s = section(html_2881, "financial")
    assert "毛利率<b>不適用（金融保險業財報結構不同）</b>" in s
    assert "ROE<b>—" not in s


def test_valuation_two_windows_rendered(html_2408):
    s = section(html_2408, "valuation")
    assert "近 3 年" in s and "近 10 年" in s


def test_appendix_new_formulas(html_2408):
    s = section(html_2408, "appendix")
    for text in ("現金流量表單季換算", "ROE、ROA", "負債比率", "自由現金流", "外資持股比例推估值", "借券賣出占已發行股數"):
        assert text in s
    assert "融券與借券賣出餘額" in s and "損益表" in s


def test_financial_cash_check_single_line_for_financial(html_2881):
    s = section(html_2881, "financial")
    assert s.count("期末現金核對不適用（現金流量表的現金定義與資產負債表不同）") == 1
    assert "期末現金核對：" not in s


def test_valuation_weekend_start_not_flagged():
    from report_helpers import NANYA
    from stock_report.data.finmind import PER

    # 2016-12-05（星期一）起的 10 年資料：區間起點 2016-12-04 為星期日，不應標註資料不足
    days = pd.bdate_range("2016-12-05", "2026-12-04").date
    data = [{"date": d.isoformat(), "stock_id": "2408", "PER": 10.0, "PBR": 1.0, "dividend_yield": 1.0} for d in days]
    fake = FakeFinMind()
    fake.override[PER] = (200, {"msg": "success", "status": 200, "data": data})
    s = section(render(build_context(sample_input(fake, company=NANYA))), "valuation")
    assert "資料不足" not in s


def test_valuation_late_start_flagged():
    from report_helpers import NANYA
    from stock_report.data.finmind import PER

    days = pd.bdate_range("2020-03-02", "2026-12-04").date
    data = [{"date": d.isoformat(), "stock_id": "2408", "PER": 10.0, "PBR": 1.0, "dividend_yield": 1.0} for d in days]
    fake = FakeFinMind()
    fake.override[PER] = (200, {"msg": "success", "status": 200, "data": data})
    s = section(render(build_context(sample_input(fake, company=NANYA))), "valuation")
    assert "近 10 年：資料不足，實際起始日 2020-03-02" in s
    assert "近 3 年：資料不足" not in s


def test_financial_section_income_unavailable():
    import httpx

    from report_helpers import NANYA
    from stock_report.data.finmind import INCOME

    fake = FakeFinMind()

    def boom(request):
        if request.url.params["dataset"] == INCOME:
            raise httpx.ConnectError("x", request=request)
        return FakeFinMind.handler(fake, request)

    fake.handler = boom
    s = section(render(build_context(sample_input(fake, company=NANYA))), "financial")
    assert "損益表無法取得：連線失敗" in s
    assert "近 4 季摘要（2025 Q4 ～ 2026 Q3）" in s
    assert "19.41%" in s  # 負債比率照常
    assert "974.25" in s  # 單季營業現金流照常
    assert "財報無此科目" not in s
    assert "毛利率<b>無法取得：連線失敗" in s


def test_estimate_tooltips_use_own_formula(html_2408):
    from stock_report.metrics import chips

    foreign = section(html_2408, "foreign")
    sbl = section(html_2408, "sbl")
    assert f'title="{chips.FOREIGN_ESTIMATE_FORMULA}"' in foreign
    assert f'title="{chips.SBL_SHARE_FORMULA}"' in sbl
    assert chips.AMOUNT_FORMULA not in foreign and chips.AMOUNT_FORMULA not in sbl
    assert f'title="{chips.AMOUNT_FORMULA}"' in section(html_2408, "institutional")


def test_ttm_heading_uses_quarter_labels(html_2408):
    assert "近 4 季摘要（2025 Q4 ～ 2026 Q3）" in section(html_2408, "financial")


def test_appendix_single_valuation_entry(html_2408):
    s = section(html_2408, "appendix")
    assert s.count("<strong>估值區間") == 1
    assert "近 3 年與近 10 年兩組區間並列" in s
    assert "<strong>股利彙總</strong>" in s


def test_sbl_rounding_note(html_2408):
    assert "可能差 1 張" in section(html_2408, "sbl")



# ---- add-market-context ----


def test_market_section(html_2408):
    s = section(html_2408, "market")
    assert "所屬類股：半導體類指數" in s
    for d in ("2026-11-27", "2026-11-06", "2026-09-04", "2026-06-10"):
        assert d in s
    assert "<svg" in s and "相對類股（百分點）" in s
    assert "來源：臺灣證券交易所 MI_5MINS_HIST" in s and "來源：臺灣證券交易所 MI_INDEX" in s


def test_market_section_tdr_no_sector():
    from stock_report.data.twse import ListedCompany

    tdr = ListedCompany("9105", "泰金寶-DR", "產業別代碼 91", None, date(2026, 12, 4), "91", 1_000_000)
    html = render(build_context(sample_input(company=tdr)))
    s = section(html, "market")
    assert "此產業別無對應類股指數" in s
    assert "相對類股" not in s and "相對大盤（百分點）" in s


def test_market_section_base_date_missing():
    from report_helpers import NANYA

    inp = sample_input(company=NANYA)
    taiex = inp.market.taiex
    taiex.frame = taiex.frame[taiex.frame["date"] != date(2026, 12, 4)]
    s = section(render(build_context(inp)), "market")
    assert "無法取得：加權指數查無報告基準日" in s
    assert "<h2>大盤與類股比較</h2>" in s


def test_peer_section(html_2408):
    from stock_report.metrics import peers

    s = section(html_2408, "peers")
    rows = re.findall(r"<tr>(.*?)</tr>", s, re.S)
    assert "（本股）" in rows[1] and "2408 南亞科" in rows[1]
    assert len(rows) == 1 + 1 + 5  # 表頭、本股、5 家同業
    assert f'title="{peers.MARKET_CAP_FORMULA}"' in s
    assert peers.PEER_NOTE in s
    assert "1 家因當日無收盤價未列入排名" in s
    assert "2026 Q3" in s and "2026-10" in s  # 各項目附資料日期


def test_peer_section_financial_na(html_2881):
    s = section(html_2881, "peers")
    assert "不適用" in s and "表中「不適用」：金融保險業財報結構不同" in s


def test_both_market_sections_unavailable():
    from report_helpers import NANYA
    from stock_report.data.models import DatasetResult, DatasetStatus
    from stock_report.report.builder import MarketData

    inp = sample_input(company=NANYA)
    inp.market = MarketData(
        taiex=DatasetResult.unavailable("加權指數", DatasetStatus.UNAVAILABLE_ERROR, "x", "連線失敗：ConnectError"),
        closes=DatasetResult.unavailable("全市場收盤行情", DatasetStatus.UNAVAILABLE_ERROR, "y", "連線失敗：ConnectError"),
    )
    html = render(build_context(inp))
    assert re.findall(r'<section data-section="([a-z]+)">', html) == SECTIONS
    assert "無法取得：連線失敗" in section(html, "market")
    assert "無法取得：無法推估市值（連線失敗" in section(html, "peers")


def test_appendix_market_formulas(html_2408):
    s = section(html_2408, "appendix")
    for text in ("<strong>交易日</strong>", "<strong>區間漲跌幅</strong>", "<strong>相對大盤、相對類股</strong>",
                 "<strong>推估市值</strong>", "<strong>同業挑選</strong>", "加權指數", "全市場收盤行情", "類股指數（半導體類指數）"):
        assert text in s


def test_sector_status_all_and_partial():
    from stock_report.data.models import SourceMeta
    from stock_report.data.twse import SectorCloses
    from stock_report.report.builder import sector_status

    d1, d2 = date(2026, 12, 4), date(2026, 11, 27)
    all_bad = SectorCloses("半導體類指數", {d1: None, d2: None}, {d1: "連線失敗：X", d2: "連線失敗：X"}, SourceMeta("s"))
    assert sector_status(all_bad) == "無法取得：連線失敗：X"
    part = SectorCloses("半導體類指數", {d1: 1.0, d2: None}, {d2: "連線失敗：X"}, SourceMeta("s"))
    assert sector_status(part) == "部分取得：1 個日期無法取得"


def test_taiex_notes_rendered():
    from report_helpers import NANYA

    inp = sample_input(company=NANYA)
    inp.market.taiex.meta.notes = ["2026-05 及更早月份的加權指數無法取得：系統忙碌"]
    s = section(render(build_context(inp)), "market")
    assert "2026-05 及更早月份的加權指數無法取得" in s
