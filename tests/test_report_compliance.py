import re

import pytest

from report_helpers import sample_input
from stock_report.ai.render import AI_DISCLAIMER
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


AI_SECTIONS = ("aishort", "ailong", "ainews")


def data_block_text(html: str) -> str:
    """資料區塊的文字：移除三個 AI 區塊與免責聲明（AI 段落另依 ai-analysis 的用語規則檢查）。"""
    for sec in AI_SECTIONS:
        html = re.sub(rf'<section data-section="{sec}">.*?</section>', "", html, flags=re.S)
    return html.replace(DISCLAIMER, "").replace(AI_DISCLAIMER, "")


def test_no_forbidden_words(html):
    text = data_block_text(html)
    for word in FORBIDDEN:
        assert word not in text, word


def test_data_report_disclaimer(html):
    assert html.count(DISCLAIMER) == 2


def test_ai_sections_excluded_from_data_scan(tmp_path):
    """render 後 AI 段落寫了「支撐」「壓力」，資料區塊的掃描不受影響，且資料區塊本身仍不含禁用詞。"""
    from pathlib import Path

    from conftest import FIXTURES
    from stock_report.cli import main
    from test_cli import run, wide_net

    assert run(tmp_path, wide_net(), "2330") == 0
    assert main(["render", "2330", "--analysis", str(FIXTURES / "ai" / "analysis_valid.md")]) == 0
    html = Path("reports/2330_2026-12-04_ai.html").read_text()
    assert "支撐" in html and "壓力" in html  # 在 AI 段落中
    text = data_block_text(html)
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
