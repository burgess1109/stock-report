"""篩選報告、facts.json、AI 理由的檢查與 screen render。"""

import json
import re
from pathlib import Path

import pytest

from stock_report.ai import analysis, render
from stock_report.cli import main
from stock_report.metrics import screener as sc
from report_helpers import NOW
from stock_report.report.screen_builder import DISCLAIMER
from test_cli_screen import FakeNet, screen
from twse_helpers import load_fixture

FORBIDDEN = ("被低估", "建議買進", "建議賣出", "買點", "賣點", "目標價", "停損")


@pytest.fixture
def made(tmp_path, monkeypatch):
    """在 tmp_path/reports 產生篩選報告；回傳 (報告路徑, facts.json 內容)。"""
    monkeypatch.chdir(tmp_path)
    assert main(["screen", "--cache-dir", str(tmp_path / "cache")], http=FakeNet().client(),
                now=lambda: NOW, sleep=lambda s: None) == 0
    report = tmp_path / "reports" / "screen_2026-12-04.html"
    return report, json.loads(report.with_name("screen_2026-12-04.facts.json").read_text(encoding="utf-8"))


def visible_text(page: str) -> str:
    """程式產生的文字，不含免責聲明與 HTML 標籤。"""
    page = re.sub(r'<p class="disclaimer">.*?</p>', "", page, flags=re.S)
    page = re.sub(r"<style>.*?</style>", "", page, flags=re.S)
    return re.sub(r"<[^>]+>", " ", page)


# ---- 6.1 報告 ----


def test_report_sections_in_order(made):
    page = made[0].read_text(encoding="utf-8")
    order = [m.group(1) for m in re.finditer(r'<section data-section="(\w+)">', page)]
    assert order == ["title", "method", "funnel", "top", "rest", "others", "appendix"]
    assert "<h1>估值偏低候選排序</h1>" in page
    assert page.count(f'<p class="disclaimer">{DISCLAIMER}</p>') == 2


def test_report_explains_financial_exclusion(made):
    page = made[0].read_text(encoding="utf-8")
    assert "金融保險業（31 家）" in page and "存託憑證（0 家）" in page
    assert "損益表沒有營業毛利" in page and "不在證交所一般業財報資料中" in page


def test_report_lists_all_params(made):
    page = made[0].read_text(encoding="utf-8")
    for label, value in sc.PARAM_LABELS:
        assert label in page and value in page


def test_report_top10_cards_and_markers(made):
    page = made[0].read_text(encoding="utf-8")
    top = made[1]["top"]
    assert len(top) == 10
    for t in top:
        assert f"<!--AI-SCREEN:{t['code']}-->" in page
    assert "分數只反映本篩選的公式，不代表公司價值或未來報酬" in page


def test_fewer_than_10_scored(tmp_path, monkeypatch):
    monkeypatch.setitem(sc.PARAMS, "shortlist", 7)
    screen(tmp_path, FakeNet())
    page = (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")
    assert page.count('<div class="card"') == 7
    rest = page.split('data-section="rest"')[1].split("</section>")[0]
    assert "<p>無</p>" in rest


def test_valuation_date_behind_base_date(tmp_path):
    net = FakeNet()
    body = load_fixture("bwibbu_all_24_17.json")
    for r in body:
        r["Date"] = "1151203"
    net.twse.screen_override["bwibbu"] = body
    screen(tmp_path, net)
    page = (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")
    assert "篩選基準日 2026-12-04；本益比資料日期 2026-12-03" in page


def test_no_external_resources(made):
    page = made[0].read_text(encoding="utf-8")
    assert not re.search(r'<script[^>]+src=|<link[^>]+href=|<img[^>]+src=|url\(', page)


def test_income_period_shown(made):
    assert "2026 Q3 96 家" in made[0].read_text(encoding="utf-8")


# ---- 6.2 用語 ----


def test_generated_text_has_no_forbidden_words(made):
    text = visible_text(made[0].read_text(encoding="utf-8"))
    assert [w for w in FORBIDDEN if w in text] == []


# ---- 7.1 facts.json ----


def test_facts_header_and_top(made):
    _, doc = made
    assert doc["code"] == "screen" and doc["base_date"] == "2026-12-04"
    first = doc["top"][0]["code"]
    assert doc["facts"][f"s.{first}.rank"]["value"] == 1


def test_facts_units_and_dates(made):
    _, doc = made
    code = doc["top"][2]["code"]
    f = doc["facts"]
    assert f[f"s.{code}.rank"]["value"] == 3 and f[f"s.{code}.rank"]["unit"] == "名"
    assert f[f"s.{code}.roe"]["unit"] == "%" and f[f"s.{code}.roe"]["date"] == "2026-09-30"
    assert f[f"s.{code}.gm_change"]["unit"] == "百分點"
    assert f[f"s.{code}.per"]["date"] == "2026-12-04" and f[f"s.{code}.score"]["unit"] == "分"
    assert f["funnel.excluded_financial"]["value"] == 31 and f["funnel.excluded_financial"]["unit"] == "家"


def test_report_records_facts_hash(made):
    report, _ = made
    page = report.read_text(encoding="utf-8")
    text = report.with_name("screen_2026-12-04.facts.json").read_text(encoding="utf-8")
    assert f'<meta name="facts-sha256" content="{render.fx.sha256(text)}">' in page


# ---- 7.2 AI 理由的檢查 ----


def analysis_text(doc, body=None, **override) -> str:
    lines = ["---", "model: test-model", "generated_at: 2026-12-07T10:00:00+08:00", f"facts_generated_at: {doc['generated_at']}", "---", ""]
    for t in doc["top"]:
        c = t["code"]
        lines += [f"## {c} {t['name']}", "### 理由", override.get(c, f"本益比 {{{{s.{c}.per}}}} 低於中位數 {{{{s.{c}.per_median}}}}。"),
                  "### 風險", f"近 4 季毛利率變化為 {{{{s.{c}.gm_change}}}}，若持續下滑則分數會降低。", ""]
    return body if body is not None else "\n".join(lines)


def check(doc, text):
    return analysis.check_screen(text, doc["facts"], doc["top"], doc["generated_at"])


def test_valid_analysis(made):
    _, doc = made
    assert check(doc, analysis_text(doc)).issues == []


def test_order_mismatch(made):
    _, doc = made
    text = analysis_text(doc)
    a, b = doc["top"][0], doc["top"][1]
    swapped = text.replace(f"## {a['code']} {a['name']}", "@@A").replace(f"## {b['code']} {b['name']}", f"## {a['code']} {a['name']}").replace("@@A", f"## {b['code']} {b['name']}")
    msgs = [i.message for i in check(doc, swapped).issues]
    assert f"段落順序與排名不符：第 1 段應為 {a['code']}" in msgs


def test_missing_risk(made):
    _, doc = made
    c = doc["top"][0]["code"]
    text = analysis_text(doc).replace(f"### 風險\n近 4 季毛利率變化為 {{{{s.{c}.gm_change}}}}，若持續下滑則分數會降低。\n", "", 1)
    assert f"{c} 缺少段落：風險" in [i.message for i in check(doc, text).issues]


def test_trade_words_and_news_and_numbers_all_listed(made):
    _, doc = made
    c = doc["top"][0]["code"]
    text = analysis_text(doc, **{c: "可逢低加碼，法說會表示需求回溫 [1]，本益比約 8 倍，一定會上漲，明顯低估。"})
    msgs = " ".join(i.message for i in check(doc, text).issues)
    assert "篩選理由不得出現買賣建議用語：加碼" in msgs
    assert "篩選理由不查新聞，不得使用引用標記" in msgs
    assert "數字必須以代號引用" in msgs
    assert "禁止的保證性用語：一定會" in msgs
    assert "篩選理由不得寫「低估」" in msgs


def test_invalid_key(made):
    _, doc = made
    c = doc["top"][0]["code"]
    text = analysis_text(doc, **{c: "相對估值 {{s.9999.rel_val}}。"})
    assert "無效代號：s.9999.rel_val" in [i.message for i in check(doc, text).issues]


def test_key_of_another_company(made):
    _, doc = made
    a, b = doc["top"][0]["code"], doc["top"][1]["code"]
    text = analysis_text(doc, **{a: f"ROE {{{{s.{b}.roe}}}}，漏斗 {{{{funnel.scored}}}}。"})
    msgs = [i.message for i in check(doc, text).issues]
    assert msgs == [f"{a} 的段落只能引用 {a} 的代號：s.{b}.roe"]


def test_wrong_name_and_count(made):
    _, doc = made
    t = doc["top"][0]
    text = analysis_text(doc).replace(f"## {t['code']} {t['name']}", f"## {t['code']} 錯名")
    assert any("公司簡稱應為" in i.message for i in check(doc, text).issues)
    short = analysis_text(doc).split(f"## {doc['top'][-1]['code']}")[0]
    assert any("段落家數必須與排名相同" in i.message for i in check(doc, short).issues)


# ---- 7.3 screen render ----


def run_render(tmp_path, *args) -> int:
    return main(["screen", "render", *args])


def test_render_merges_without_requests(made, tmp_path, capsys):
    report, doc = made
    a = tmp_path / "a.md"
    a.write_text(analysis_text(doc), encoding="utf-8")
    records = tmp_path / "records" / "advice.jsonl"
    assert run_render(tmp_path, "--analysis", str(a)) == 0  # 不傳 http：若有網路請求，conftest 會擋下
    out = report.with_name("screen_2026-12-04_ai.html")
    page = out.read_text(encoding="utf-8")
    assert f"報告：{Path('reports') / out.name}" in capsys.readouterr().out
    assert page.count("AI 生成｜模型：test-model") == 10 and "<!--AI-SCREEN:" not in page
    assert page.count(render.SCREEN_DISCLAIMER) == 2 and "證券投資信託及顧問法" in page
    assert "篩選基準日 2026-12-04" in page
    assert not records.exists()
    assert report.read_text(encoding="utf-8").count("<!--AI-SCREEN:") == 10  # 原報告不變


def test_render_without_report(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    a = tmp_path / "a.md"
    a.write_text("x", encoding="utf-8")
    assert run_render(tmp_path, "--analysis", str(a)) == 1
    assert "請先執行 stock-report screen" in capsys.readouterr().err


def test_render_rejects_modified_facts(made, tmp_path, capsys):
    report, doc = made
    path = report.with_name("screen_2026-12-04.facts.json")
    path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    a = tmp_path / "a.md"
    a.write_text(analysis_text(doc), encoding="utf-8")
    assert run_render(tmp_path, "--analysis", str(a)) == 1
    assert "請重新執行 stock-report screen" in capsys.readouterr().err


def test_render_failed_check_exit_4(made, tmp_path, capsys):
    _, doc = made
    c = doc["top"][0]["code"]
    a = tmp_path / "a.md"
    a.write_text(analysis_text(doc, **{c: "建議停損。"}), encoding="utf-8")
    assert run_render(tmp_path, "--analysis", str(a)) == 4
    assert "停損" in capsys.readouterr().err
    assert not (tmp_path / "reports" / "screen_2026-12-04_ai.html").exists()


def test_render_rejects_stock_report(made, tmp_path, capsys):
    _, doc = made
    assert main(["2330", "--cache-dir", str(tmp_path / "cache")], http=FakeNet().client(), now=lambda: NOW, sleep=lambda s: None) == 0
    stock = tmp_path / "reports" / "2330_2026-12-04.html"
    a = tmp_path / "a.md"
    a.write_text("---\nmodel: m\ngenerated_at: 2026-12-07T10:00:00+08:00\nfacts_generated_at: x\n---\n", encoding="utf-8")
    capsys.readouterr()
    assert run_render(tmp_path, "--analysis", str(a), "--report", str(stock)) == 1
    assert "不是篩選報告" in capsys.readouterr().err
    assert not (tmp_path / "reports" / "2330_2026-12-04_ai.html").exists()
