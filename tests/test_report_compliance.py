import re

import pytest

from report_helpers import sample_input
from stock_report.report.builder import DISCLAIMER, build_context, render

FORBIDDEN = ["支撐", "壓力", "買點", "賣點", "目標價", "停損", "建議買進", "建議賣出"]


@pytest.fixture(scope="module", params=["2330", "2408", "2881"])
def html(request) -> str:
    """一般股、含財報與借券的 2408、金融業 2881，確保新區塊也受合規檢查。"""
    from report_helpers import COMPANY, FUBON, NANYA

    company = {"2330": COMPANY, "2408": NANYA, "2881": FUBON}[request.param]
    return render(build_context(sample_input(company=company)))


def test_no_external_resources(html):
    assert not re.search(r"<script[^>]*\bsrc=", html, re.I)
    assert not re.search(r"<link[^>]*\bhref=", html, re.I)
    assert not re.search(r"<img[^>]*\bsrc=", html, re.I)
    assert not re.search(r"url\(", html, re.I)


def test_no_forbidden_words(html):
    text = html.replace(DISCLAIMER, "")
    for word in FORBIDDEN:
        assert word not in text, word


def test_up_down_classes(html):
    # 正值套紅（up）、負值套綠（down）
    for m in re.finditer(r'<td class="(up|down|flat)">([+\-]?[\d,]+(?:\.\d+)?)', html):
        cls, value = m.group(1), float(m.group(2).replace(",", ""))
        assert cls == ("up" if value > 0 else "down" if value < 0 else "flat"), m.group(0)
    assert 'class="up"' in html and 'class="down"' in html


def test_css_colors(html):
    assert "--up: #d32f2f" in html and "--down: #2e7d32" in html


def test_token_not_in_report(monkeypatch):
    monkeypatch.setenv("FINMIND_TOKEN", "SECRET-XYZ")
    assert "SECRET-XYZ" not in render(build_context(sample_input()))
