"""篩選報告、facts.json、AI 理由的檢查與 screen render。"""

import html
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
    page = html.unescape(made[0].read_text(encoding="utf-8"))  # 參數中的「>」「≥」在 HTML 中會被跳脫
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


def test_report_card_shows_risk_flags(made):
    report, doc = made
    page = report.read_text(encoding="utf-8")
    code = doc["top"][0]["code"]
    card = page.split(f'data-code="{code}"')[1].split("<!--AI-SCREEN:")[0]
    for name in ("自由現金流為負", "負債比偏高", "ROE 下降", "業外收益占比高"):
        assert f"<td>{name}</td>" in card
    assert "不影響分數與排名" in card and "品質用 ROE" in card and "近 4 季營業費用率" in card
    assert "營業利益率變化" not in page and "今年累計營收年增率" not in page


def test_report_marks_capped_total(tmp_path, monkeypatch):
    monkeypatch.setitem(sc.PARAMS, "trend_floor", 101.0)  # 讓每家都低於下限
    screen(tmp_path, FakeNet())
    page = (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")
    assert "趨勢分數低於 101，總分上限 50；上限前的總分為" in page
    f = json.loads((tmp_path / "out" / "screen.facts.json").read_text(encoding="utf-8"))["facts"]
    top = [k for k in f if k.endswith(".score") and k.startswith("s.")]
    assert all(f[k]["value"] <= 50 for k in top)


def test_report_notes_missing_full_years(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "full_years", lambda end: [1990, 1989, 1988])
    screen(tmp_path, FakeNet())
    page = (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")
    assert "近 3 個完整年度 ROE 不足，品質分數只用近 4 季" in page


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


def test_facts_risk_codes(made):
    _, doc = made
    f = doc["facts"]
    code = doc["top"][0]["code"]
    for m, unit in (("opex_ratio", "%"), ("opex_change", "百分點"), ("revenue_3m_yoy", "%"), ("roe_3y_avg", "%"),
                    ("roe_quality", "%"), ("fcf", "億元"), ("debt_ratio", "%"), ("roe_change", "百分點"),
                    ("ni_to_oi", "倍"), ("flags", "文字"), ("score_raw", "分")):
        assert f[f"s.{code}.{m}"]["unit"] == unit
    assert isinstance(f[f"s.{code}.flags"]["value"], str) and f[f"s.{code}.flags"]["value"]
    assert f[f"s.{code}.fcf"]["date"] == "2026-09-30" and f[f"s.{code}.revenue_3m_yoy"]["date"] == "2026-10"
    assert not [k for k in f if k.endswith((".om_change", ".revenue_ytd_yoy"))]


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


def test_ai_must_not_write_risk_level(made):
    _, doc = made
    c = doc["top"][0]["code"]
    text = analysis_text(doc).replace(f"## {doc['top'][1]['code']}", f"### 風險等級\n高\n\n## {doc['top'][1]['code']}", 1)
    assert f"{c} 有不允許的段落：風險等級" in [i.message for i in check(doc, text).issues]


def test_risk_without_code(made):
    _, doc = made
    c = doc["top"][0]["code"]
    text = analysis_text(doc).replace(f"近 4 季毛利率變化為 {{{{s.{c}.gm_change}}}}，若持續下滑則分數會降低。", "景氣循環股。", 1)
    assert [i.message for i in check(doc, text).issues] == [f"{c} 的風險段落至少要引用一個代號"]


def test_removed_codes_are_invalid(made):
    _, doc = made
    c = doc["top"][0]["code"]
    msgs = [i.message for i in check(doc, analysis_text(doc, **{c: f"{{{{s.{c}.om_change}}}}、{{{{s.{c}.revenue_ytd_yoy}}}}。"})).issues]
    assert f"無效代號：s.{c}.om_change" in msgs and f"無效代號：s.{c}.revenue_ytd_yoy" in msgs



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
    assert page.count('class="risk-level') == 10 and "依固定規則判斷，不影響排名" in page and "AI 風險等級" not in page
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


def test_risk_level_in_card_and_facts(made):
    report, doc = made
    page = report.read_text(encoding="utf-8")
    f = doc["facts"]
    for t in doc["top"]:
        c = t["code"]
        level, reason = f[f"s.{c}.risk_level"]["value"], f[f"s.{c}.risk_level"]["note"]
        assert level in ("高", "中", "低") and reason
        card = page.split(f'data-code="{c}"')[1].split("<!--AI-SCREEN:")[0]
        assert f"風險等級：{level}</span>" in card and f"（{reason}；依固定規則判斷，不影響排名）" in card
        assert (level == "高") == (f[f"s.{c}.flags"]["value"] != "無")
    rest = page.split('data-section="rest"')[1].split("</section>")[0]
    assert "<th>風險等級</th>" in rest


def test_render_rejects_old_screen_schema(made, tmp_path, capsys):
    report, doc = made
    path = report.with_name("screen_2026-12-04.facts.json")
    old = json.loads(path.read_text(encoding="utf-8"))
    old["schema_version"] = 1
    text = render.fx.dumps(old)
    path.write_text(text, encoding="utf-8")
    page = report.read_text(encoding="utf-8")
    report.write_text(re.sub(r'(<meta name="facts-sha256" content=")[0-9a-f]{64}', r"\g<1>" + render.fx.sha256(text), page), encoding="utf-8")
    a = tmp_path / "a.md"
    a.write_text(analysis_text(doc), encoding="utf-8")
    assert run_render(tmp_path, "--analysis", str(a)) == 1
    assert "篩選公式已更新" in capsys.readouterr().err
    assert not report.with_name("screen_2026-12-04_ai.html").exists()


def test_screen_facts_schema_version(made):
    assert made[1]["schema_version"] == 2 and render.fx.SCHEMA_VERSION == 1  # 個股報告的版本不變
