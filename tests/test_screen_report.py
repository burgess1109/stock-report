"""篩選報告、facts.json、AI 理由的檢查與 screen render。"""

import html
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from stock_report.ai import analysis, render
from stock_report.cli import main
from stock_report.metrics import screener as sc
from report_helpers import NOW
from stock_report.report import screen_builder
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
    for label, value in sc.param_labels():
        assert label in page and value in page
    method = page.split('data-section="method"')[1].split("</section>")[0]
    # stock-screener「參數固定」列出的每一項
    for value in ("金融保險業（17）", "存託憑證（91）", "近 20 個交易日", "1,000 萬元", "評分達 40 家", "已檢查 80 家", "8%",
                  "≥ 0.5", "時 50 分", "≥ 600 日", "3 年", "容許 14 日", "近 10 年，排除", "50 + 32.5 × (趨勢分數 ÷ 30)³",
                  "負債比率 > 60%", "ROE 變化 ≤ -5 個百分點", "稅後淨利 ÷ 營業利益 ≥ 1.2", "≥ 15 個百分點", "2,000 萬元",
                  "估值 50%", "10 名", "各自 5 家", "−5～+5 個百分點", "−20%～+20%", "20% 以上對應 100 分"):
        assert value in method, value


def test_report_text_follows_params(tmp_path, monkeypatch):
    """篩選說明與附錄公式的門檻由 PARAMS 產生，參數改變時文字跟著改變。"""
    monkeypatch.setitem(sc.PARAMS, "max_scored", 30)
    monkeypatch.setitem(sc.PARAMS, "min_turnover", 15_000_000)
    monkeypatch.setitem(sc.PARAMS, "min_valuation_days", 550)
    monkeypatch.setitem(sc.PARAMS, "low_liquidity_turnover", 30_000_000)
    monkeypatch.setitem(sc.PARAMS, "min_industry_size", 1000)  # 讓產業別改用全市場中位數，顯示家數門檻
    monkeypatch.setitem(sc.PARAMS, "weights", {"估值": 0.4, "品質": 0.3, "趨勢": 0.3})
    monkeypatch.chdir(tmp_path)
    assert main(["screen", "--cache-dir", str(tmp_path / "cache")], http=FakeNet().client(),
                now=lambda: NOW, sleep=lambda s: None) == 0
    page = html.unescape((tmp_path / "reports" / "screen_2026-12-04.html").read_text(encoding="utf-8"))
    method = page.split('data-section="method"')[1].split("</section>")[0]
    appendix = page.split('data-section="appendix"')[1].split("</section>")[0]
    assert "評分達 30 家" in method and "評分達 40 家" not in method
    for value in ("評分達 30 家", "< 1,500 萬元", "少於 550 日", "< 3,000 萬元"):
        assert value in appendix, value
    assert "1,000 萬元" not in appendix and "600 日" not in appendix and "2,000 萬元" not in appendix
    assert "家數不足 5 家" not in page and "權重 50%／25%／25%" not in page
    assert "總分上限 = 50 + 29 × (趨勢分數 ÷ 30)³" in appendix
    assert "家數不足 1000 家" in method
    assert "權重 40%／30%／30%" in page


def test_report_card_contents(made):
    report, doc = made
    page = report.read_text(encoding="utf-8")
    code = doc["top"][0]["code"]
    card = page.split(f'data-code="{code}"')[1].split("<!--AI-SCREEN:")[0]
    for text in ("比值平均", "近 3 個完整年度 ROE 平均", "採用 3 年", "近 4 季營業現金流 ÷ 獲利", "營業現金流", "營業利益",
                 "稅後淨利", "近 20 日成交金額中位數", "萬元", "個；不影響分數與排名"):
        assert text in card, text
    assert "平均成交量" not in card and "÷ 稅後淨利" not in card


def test_report_fallback_industries_per_metric(tmp_path, monkeypatch):
    real = sc.stage1

    def one_fallback(*args):
        s1 = real(*args)
        m = s1.medians["24"]
        m.per_fallback, m.per_size = True, 4
        return s1

    monkeypatch.setattr(sc, "stage1", one_fallback)
    screen(tmp_path, FakeNet())
    page = (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")
    assert "半導體業：本益比家數不足 5 家，改用全市場中位數（母體 4 家）" in page
    assert "股價淨值比家數不足" not in page


def test_report_top10_cards_and_markers(made):
    page = made[0].read_text(encoding="utf-8")
    top = made[1]["top"]
    assert len(top) == 10
    for t in top:
        assert f"<!--AI-SCREEN:{t['code']}-->" in page
    assert "分數只反映本篩選的公式，不代表公司價值或未來報酬" in page


def test_fewer_than_10_scored(tmp_path, monkeypatch):
    monkeypatch.setitem(sc.PARAMS, "max_scored", 7)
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
    monkeypatch.setattr(sc, "trend_cap", lambda trend: 40.0)  # 低於 fixture 的總分 43.20，讓每家都套用上限
    screen(tmp_path, FakeNet())
    page = (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")
    assert re.search(r"趨勢分數 \d+\.\d{2} 低於 30，總分上限 40\.00；上限前的總分為 \d+\.\d{2}", page)
    f = json.loads((tmp_path / "out" / "screen.facts.json").read_text(encoding="utf-8"))["facts"]
    top = [k for k in f if k.endswith(".score") and k.startswith("s.")]
    assert all(f[k]["value"] == 40 for k in top)
    assert all("總分上限 40.00" in f[k]["note"] for k in top)


def test_report_does_not_mark_cap_above_raw(made):
    report, doc = made
    f = doc["facts"]
    page = report.read_text(encoding="utf-8")
    for t in doc["top"]:
        c = t["code"]
        card = page.split(f'data-code="{c}"')[1].split("<!--AI-SCREEN:")[0]
        assert ("總分上限" in card) == (f[f"s.{c}.score"]["value"] < f[f"s.{c}.score_raw"]["value"])


def test_report_notes_missing_full_years(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "full_years", lambda end: [1990, 1989, 1988])
    screen(tmp_path, FakeNet())
    page = (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")
    assert "近 3 個完整年度只有 0 年，品質分數上限 50" in page
    f = json.loads((tmp_path / "out" / "screen.facts.json").read_text(encoding="utf-8"))["facts"]
    quality = [k for k in f if k.endswith(".score_quality")]
    assert quality and all(f[k]["value"] <= 50 for k in quality)
    # 品質分數未達 50 而沒有被壓低的公司，facts.json 也與卡片一樣標註
    assert all(f[k]["note"] == "近 3 個完整年度只有 0 年，品質分數上限 50" for k in quality)
    avg = [k for k in f if k.endswith(".roe_3y_avg")]
    assert all(f[k]["value"] is None and "採用 0 年" in f[k]["note"] for k in avg)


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
    assert not [k for k in f if k.endswith((".om_change", ".revenue_ytd_yoy", ".ocf_to_ni", ".volume_avg20"))]


def test_facts_new_codes(made):
    _, doc = made
    f = doc["facts"]
    code = doc["top"][0]["code"]
    for m, unit in (("ocf_to_profit", "倍"), ("rel_val", "倍"), ("rel_val_avg", "倍"), ("turnover_median20", "萬元")):
        assert f[f"s.{code}.{m}"]["unit"] == unit
    assert f[f"s.{code}.ocf_to_profit"]["date"] == "2026-09-30"
    assert f[f"s.{code}.rel_val"]["value"] >= f[f"s.{code}.rel_val_avg"]["value"]
    assert isinstance(f[f"s.{code}.turnover_median20"]["value"], int)
    assert "採用 3 年" in f[f"s.{code}.roe_3y_avg"]["note"]


def test_facts_turnover_in_wan():
    row = {"turnover_median20": sc.turnover_wan(1_234_567_890)}
    assert row["turnover_median20"] == 123457
    fact = {"value": 123457, "unit": "萬元"}
    assert render.fx.format_value(fact) == "123,457 萬元"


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
    codes = ("om_change", "revenue_ytd_yoy", "ocf_to_ni", "volume_avg20")
    text = "、".join(f"{{{{s.{c}.{m}}}}}" for m in codes) + "。"
    msgs = [i.message for i in check(doc, analysis_text(doc, **{c: text})).issues]
    assert all(f"無效代號：s.{c}.{m}" in msgs for m in codes)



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
        flags = f[f"s.{c}.flags"]["value"]
        hits = 0 if flags == "無" else len(flags.split("、"))
        assert (level == "高") == (hits >= 2)
        if hits:
            assert reason.startswith(f"{hits} 個標記成立：")
    rest = page.split('data-section="rest"')[1].split("</section>")[0]
    assert "<th>風險等級</th>" in rest and "<th>成立標記數</th>" in rest


def test_render_rejects_old_screen_schema(made, tmp_path, capsys):
    report, doc = made
    path = report.with_name("screen_2026-12-04.facts.json")
    old = json.loads(path.read_text(encoding="utf-8"))
    old["schema_version"] = 2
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
    assert made[1]["schema_version"] == 3 and render.fx.SCHEMA_VERSION == 1  # 個股報告的版本不變


# ---- 暫定排名與漏斗 ----


def tentative_run(tmp_path):
    net = FakeNet(quota_after=5 * 3)  # 前 3 家評分，第 4 家額度用完
    screen(tmp_path, net)
    page = (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")
    return page, json.loads((tmp_path / "out" / "screen.facts.json").read_text(encoding="utf-8"))["facts"]


def test_tentative_banner_and_rank(tmp_path):
    page, f = tentative_run(tmp_path)
    n = f["funnel.not_checked"]["value"]
    title = page.split('data-section="title"')[1].split("</section>")[0]
    assert f"排名為暫定：FinMind 請求額度用完，1 家未評分、{n} 家未檢查，這些公司可能評分更高" in title
    assert "第 1 名（暫定）" in page
    others = page.split('data-section="others"')[1].split("</section>")[0]
    assert "第二段排除、未評分與未檢查" in others and others.count("<td>未檢查</td>") == n


def test_tentative_rank_note_in_facts(tmp_path):
    _, f = tentative_run(tmp_path)
    ranks = [k for k in f if k.endswith(".rank")]
    assert ranks and all(f[k]["note"] == "暫定" for k in ranks)


def test_funnel_lists_checked_over_limit_and_not_checked(made):
    report, doc = made
    f = doc["facts"]
    for key, label in (("checked", "已檢查"), ("over_limit", "超過第二段檢查上限"), ("not_checked", "未檢查：FinMind 請求額度已用完")):
        assert f[f"funnel.{key}"]["unit"] == "家" and f[f"funnel.{key}"]["note"] == label
    funnel = report.read_text(encoding="utf-8").split('data-section="funnel"')[1].split("</section>")[0]
    assert "<td>已檢查</td>" in funnel and "<td>超過第二段檢查上限</td>" in funnel


def test_funnel_relations_hold(made):
    """以 fixture 實跑：漏斗的四個關係都成立。"""
    f = made[1]["facts"]
    n = {k.split(".", 1)[1]: v["value"] for k, v in f.items() if k.startswith("funnel.")}
    assert n["listed"] == n["excluded_financial"] + n["excluded_dr"] + n["scope"]
    stage1 = ("no_per", "no_pbr", "low_turnover", "operating_loss", "no_operating_income", "no_income", "not_cheap", "passed")
    assert n["scope"] == sum(n[k] for k in stage1)
    assert n["passed"] == n["checked"] + n["over_limit"] + n["not_checked"]
    stage2 = ("excluded_oi_ttm", "excluded_net_loss", "excluded_roe", "excluded_cash", "unscored", "scored")
    assert n["checked"] == sum(n[k] for k in stage2)


def test_funnel_check_lists_every_mismatch():
    rows = [("listed", "上市公司清單", 10), ("excluded_financial", "排除：金融保險業", 1), ("excluded_dr", "排除：存託憑證", 1),
            ("scope", "篩選範圍", 7), ("no_per", "初篩排除：無本益比", 2), ("passed", "通過初篩", 5),
            ("checked", "已檢查", 3), ("over_limit", "超過第二段檢查上限", 2), ("not_checked", "未檢查", 0),
            ("unscored", "未評分", 1), ("scored", "評分", 1)]
    rows += [(k, k, 0) for k in screen_builder.STAGE1_EXCLUDED + screen_builder.STAGE2_EXCLUDED if k != "no_per"]
    with pytest.raises(screen_builder.FunnelMismatchError) as exc:
        screen_builder.check_funnel(rows)
    assert str(exc.value) == ("漏斗家數不一致：上市公司清單 10 家 ≠ 排除金融保險業、存託憑證與篩選範圍合計 9 家；"
                              "已檢查 3 家 ≠ 第二段排除、未評分、評分合計 2 家")


def test_finmind_fetched_range_in_appendix(made):
    """資料來源表列出第二段 FinMind 資料的取得時間範圍與來自快取的資料集數，並說明資料為取得當時的版本。"""
    page = made[0].read_text(encoding="utf-8")
    appendix = page.split('data-section="appendix"')[1].split("</section>")[0]
    row = appendix.split("<td>FinMind 第二段資料</td>")[1].split("</tr>")[0]
    checked = made[1]["facts"]["funnel.checked"]["value"]
    assert "2026-12-04 22:00 ～ 2026-12-04 22:00" in row  # 測試時鐘固定在 NOW，全部在同一時間取得
    assert f"共 {checked * 5} 個資料集，來自快取 0 個" in row
    assert "所有資料為取得當時的版本，不是篩選基準日當時可得的版本" in appendix


def test_finmind_fetched_range_not_requested():
    inp = type("Inp", (), {"finmind": {}})()
    row = screen_builder.finmind_row(inp)
    assert (row["fetched_text"], row["status"]) == (None, "未請求")


def test_finmind_fetched_range_counts_cache(tmp_path):
    """同一份快取重跑：第二段的資料集全部來自快取，取得時間仍為第一次取得的時間。"""
    screen(tmp_path, FakeNet())
    screen(tmp_path, FakeNet())
    page = (tmp_path / "out" / "screen.html").read_text(encoding="utf-8")
    row = page.split("<td>FinMind 第二段資料</td>")[1].split("</tr>")[0]
    n = json.loads((tmp_path / "out" / "screen.facts.json").read_text(encoding="utf-8"))["facts"]["funnel.checked"]["value"]
    assert f"共 {n * 5} 個資料集，來自快取 {n * 5} 個" in row and "2026-12-04 22:00" in row


def test_method_states_scope_and_cheap_definition(made):
    """篩選說明寫明只含上市公司與「估值偏低」的定義；前 10 名區塊不再重複定義。"""
    page = made[0].read_text(encoding="utf-8")
    method = page.split('data-section="method"')[1].split("</section>")[0]
    top = page.split('data-section="top"')[1].split("</section>")[0]
    assert "篩選範圍只含證交所上市公司，不含上櫃、興櫃公司" in method
    assert "「估值偏低」指本益比與股價淨值比都低於比較用的中位數（產業別或全市場），不表示價格低於公司價值" in method
    assert "「估值偏低」指" not in top
    text = visible_text(page)
    assert not [w for w in FORBIDDEN if w in text]


def test_income_period_latest_cumulative(made):
    """損益表期別以「最新一期累計數」描述，列出所用的年度與季別。"""
    page = made[0].read_text(encoding="utf-8")
    method = page.split('data-section="method"')[1].split("</section>")[0]
    assert "一般業綜合損益表的期別：2026 Q3" in method and "最新一期累計數" in method
    assert "今年累計數" not in page and "今年累計營業利益" not in page


def test_formula_explains_not_checked(made):
    appendix = made[0].read_text(encoding="utf-8").split('data-section="appendix"')[1]
    assert "未檢查家數 = min(通過初篩家數, 80) − 已檢查家數，即檢查上限 80 家內尚未檢查的家數" in appendix
    assert "代號以字串比較" in appendix


def test_income_period_label_for_previous_year():
    """2027-02 執行、最新一期為 2026 Q3：期別標示為「2026 Q3」。"""
    income = type("R", (), {"ok": True, "frame": pd.DataFrame({"year": [2026, 2026, 2026], "quarter": [3, 3, 2]})})()
    inp = type("Inp", (), {"income": income})()
    assert screen_builder.income_periods(inp) == [("2026 Q3", 2), ("2026 Q2", 1)]


def test_funnel_keys_grouped(made):
    """funnel() 的每個家數都屬於某個勾稽關係：新增排除原因但忘了分組時失敗。"""
    keys = [k.split(".", 1)[1] for k in made[1]["facts"] if k.startswith("funnel.")]
    used = {key for _, key, _, parts in screen_builder.FUNNEL_RELATIONS for key in (key, *parts)}
    assert set(keys) <= used and len(keys) == len(set(keys))


def test_finmind_fetched_range_with_failures():
    """有候選股但資料集取得失敗：狀態列出無法取得的數量；全部失敗時沒有取得時間，不寫「未請求」。"""
    from datetime import datetime
    from stock_report.config import TAIPEI
    from stock_report.data.models import DatasetResult, DatasetStatus, SourceMeta

    def ok(dt, cached):
        return DatasetResult("本益比", DatasetStatus.OK, SourceMeta(source="FinMind", fetched_at=dt, from_cache=cached))

    fail = DatasetResult.unavailable("本益比", DatasetStatus.UNAVAILABLE_QUOTA, "FinMind", "額度用完")
    t1, t2 = datetime(2026, 12, 8, 21, 5, tzinfo=TAIPEI), datetime(2026, 12, 10, 11, 30, tzinfo=TAIPEI)
    inp = type("Inp", (), {"finmind": {"1301": {"a": ok(t1, True), "b": ok(t2, False)}, "2002": {"a": fail}}})()
    row = screen_builder.finmind_row(inp)
    assert row["fetched_text"] == "2026-12-08 21:05 ～ 2026-12-10 11:30"
    assert row["status"] == "共 2 個資料集，來自快取 1 個；無法取得 1 個"
    inp = type("Inp", (), {"finmind": {"2002": {"a": fail}}})()
    row = screen_builder.finmind_row(inp)
    assert (row["fetched_text"], row["status"]) == (None, "共 0 個資料集，來自快取 0 個；無法取得 1 個")


# ---- 篩選設定 ----


def made_with(tmp_path, monkeypatch, config: str):
    """以 tmp_path/screen.toml 產生篩選報告；回傳 (報告路徑, facts.json 內容)。"""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "screen.toml").write_text(config, encoding="utf-8")
    assert main(["screen", "--cache-dir", str(tmp_path / "cache")], http=FakeNet().client(),
                now=lambda: NOW, sleep=lambda s: None) == 0
    report = tmp_path / "reports" / "screen_2026-12-04.html"
    return report, json.loads(report.with_name("screen_2026-12-04.facts.json").read_text(encoding="utf-8"))


def section(page: str, name: str) -> str:
    return page.split(f'data-section="{name}"')[1].split("</section>")[0]


def test_top_15_cards_and_rest(tmp_path, monkeypatch):
    """spec「前 15 名」：區塊標題、15 張卡片，其餘從第 16 名開始。"""
    report, doc = made_with(tmp_path, monkeypatch, "[report]\ntop = 15\n")
    page = report.read_text(encoding="utf-8")
    assert "<h2>前 15 名</h2>" in page and page.count('<div class="card"') == 15 and len(doc["top"]) == 15
    rest = section(page, "rest")
    assert "第 16 名以後" in rest and re.search(r"<tr><td>16</td>", rest)
    assert "由 AI 替前 15 名寫出" in page and "前 10 名" not in page


def test_top_default_title(made):
    page = made[0].read_text(encoding="utf-8")
    assert "<h2>前 10 名</h2>" in page and "第 11 名以後" in page


def test_template_has_no_fixed_top_count():
    text = (Path(screen_builder.__file__).parent / "templates" / "screen.html.j2").read_text(encoding="utf-8")
    assert "10 名" not in text


def test_config_table_with_file(tmp_path, monkeypatch):
    """spec「使用設定檔」。"""
    report, _ = made_with(tmp_path, monkeypatch, "[report]\ntop = 15\n[per]\nmax = 12\n")
    method = section(report.read_text(encoding="utf-8"), "method")
    assert "設定檔：screen.toml" in method and str(tmp_path) not in method
    rows = dict((m.group(1), (m.group(2), m.group(3))) for m in re.finditer(
        r"<tr><td>([a-z_.]+)</td><td[^>]*>([^<]*)</td><td>([^<]*)</td></tr>", method))
    assert rows["report.top"] == ("15 名", "設定檔") and rows["per.max"] == ("12 倍", "設定檔")
    assert rows["price.min"] == ("不限", "預設") and rows["industry.only"] == ("不限", "預設")


def test_config_table_without_file(made):
    """spec「未使用設定檔」。"""
    method = section(made[0].read_text(encoding="utf-8"), "method")
    assert "未使用設定檔" in method
    sources = re.findall(r"<tr><td>[a-z_.]+</td><td[^>]*>[^<]*</td><td>([^<]*)</td></tr>", method)
    assert len(sources) == 7 and set(sources) == {"預設"}
    assert "<td>report.top</td><td style=\"text-align:left\">10 名</td>" in method


def test_funnel_check_strict_for_fixed_keys():
    """只有使用者篩選條件可以不在漏斗中；固定項目漏列時報錯，即使家數剛好為 0。"""
    rows = [("listed", "", 1), ("excluded_financial", "", 0), ("excluded_dr", "", 0), ("scope", "", 1),
            ("no_per", "", 0), ("no_pbr", "", 0), ("low_turnover", "", 0), ("operating_loss", "", 0),
            ("no_operating_income", "", 0), ("not_cheap", "", 1), ("passed", "", 0),
            ("checked", "", 0), ("over_limit", "", 0), ("not_checked", "", 0),
            ("excluded_oi_ttm", "", 0), ("excluded_net_loss", "", 0), ("excluded_roe", "", 0), ("excluded_cash", "", 0),
            ("unscored", "", 0), ("scored", "", 0)]  # 少了 no_income；使用者條件全部未列出
    with pytest.raises(KeyError, match="no_income"):
        screen_builder.check_funnel(rows)
    screen_builder.check_funnel(rows + [("no_income", "", 0)])  # 補上後通過，使用者條件以 0 計


def test_funnel_user_reasons_only_when_set(tmp_path, monkeypatch):
    report, doc = made_with(tmp_path, monkeypatch, "[dividend_yield]\nmin = 3\n")
    funnel = section(report.read_text(encoding="utf-8"), "funnel")
    assert "初篩排除：殖利率未達門檻" in funnel and "查無股價" not in funnel and "本益比高於上限" not in funnel
    n = {k.split(".", 1)[1]: v["value"] for k, v in doc["facts"].items() if k.startswith("funnel.")}
    assert n["low_yield"] > 0
    assert n["scope"] == sum(n.get(k, 0) for k in screen_builder.STAGE1_EXCLUDED) + n["passed"]
    used = {key for _, key, _, parts in screen_builder.FUNNEL_RELATIONS for key in (key, *parts)}
    assert set(n) <= used


def test_card_shows_close_and_yield(made):
    page = made[0].read_text(encoding="utf-8")
    code = made[1]["top"][0]["code"]
    card = page.split(f'<div class="card" data-code="{code}">')[1].split("<!--AI-SCREEN")[0]
    fact = made[1]["facts"][f"s.{code}.close"]
    assert "<td>收盤價</td>" in card and "<td>殖利率</td>" in card and "未還原除權息" in card
    assert fact["unit"] == "元" and fact["value"] is not None and fact["date"] == "2026-12-04"


def test_card_close_date_differs(made, tmp_path):
    """spec「卡片顯示收盤價的日期」「收盤價代號」：第 1 名在篩選基準日無成交時，改用 2026-12-03 的收盤價並標示日期。"""
    from twse_helpers import daily_all_payload

    code = made[1]["top"][0]["code"]
    body = daily_all_payload("20261204")
    for t in body["tables"]:
        if "每日收盤行情" in str(t.get("title")):
            ci, pi = t["fields"].index("證券代號"), t["fields"].index("收盤價")
            for r in t["data"]:
                if r[ci] == code:
                    r[pi] = "--"
    prev = next(r for t in daily_all_payload("20261203")["tables"] if "每日收盤行情" in str(t.get("title"))
                for r in t["data"] if r[0] == code)
    net = FakeNet()
    net.twse.screen_override["daily_20261204"] = body
    assert screen(tmp_path / "second", net) == 0
    out = tmp_path / "second" / "out"
    doc = json.loads((out / "screen.facts.json").read_text(encoding="utf-8"))
    fact = doc["facts"][f"s.{code}.close"]
    assert fact["date"] == "2026-12-03" and fact["value"] == float(prev[8].replace(",", "")) and "篩選基準日無成交" in fact["note"]
    page = (out / "screen.html").read_text(encoding="utf-8")
    card = page.split(f'<div class="card" data-code="{code}">')[1].split("<!--AI-SCREEN")[0]
    assert "2026-12-03<span class=\"note\">（篩選基準日無成交）</span>" in card


def test_facts_close_and_yield_codes(made):
    """spec「殖利率代號」：沒有設定檔時也列出。"""
    facts = made[1]["facts"]
    for t in made[1]["top"]:
        assert facts[f"s.{t['code']}.dividend_yield"]["unit"] == "%"
        assert f"s.{t['code']}.close" in facts


def test_facts_records_config(tmp_path, monkeypatch):
    """spec「記錄設定」：top 20 個元素，config 記錄設定。"""
    _, doc = made_with(tmp_path, monkeypatch, "[report]\ntop = 20\n")
    assert len(doc["top"]) == 20 and doc["config"]["path"] == "screen.toml" and doc["config"]["top"] == 20
    assert doc["config"]["price_min"] is None and doc["schema_version"] == 3


def test_analysis_count_follows_top(tmp_path, monkeypatch):
    """top 15 家時只寫 10 段會失敗，錯誤訊息列出應為 15 家；寫滿 15 段則通過。"""
    _, doc = made_with(tmp_path, monkeypatch, "[report]\ntop = 15\n")
    assert check(doc, analysis_text(doc)).issues == []
    short = dict(doc, top=doc["top"][:10])
    msgs = [i.message for i in check(doc, analysis_text(short)).issues]
    assert "段落家數必須與排名相同：應為 15 家，目前為 10 家" in msgs


def test_render_top_15(tmp_path, monkeypatch, capsys):
    report, doc = made_with(tmp_path, monkeypatch, "[report]\ntop = 15\n")
    a = tmp_path / "a.md"
    a.write_text(analysis_text(doc), encoding="utf-8")
    assert run_render(tmp_path, "--analysis", str(a)) == 0
    page = report.with_name("screen_2026-12-04_ai.html").read_text(encoding="utf-8")
    assert page.count("AI 生成｜模型：test-model") == 15 and "<!--AI-SCREEN:" not in page


def test_render_old_facts_without_config(made, tmp_path, capsys):
    """spec「加入設定功能前的篩選報告」：沒有 config 的 facts.json 照常 render。"""
    report, doc = made
    path = report.with_name("screen_2026-12-04.facts.json")
    old = json.loads(path.read_text(encoding="utf-8"))
    del old["config"]
    text = render.fx.dumps(old)
    path.write_text(text, encoding="utf-8")
    page = report.read_text(encoding="utf-8")
    report.write_text(re.sub(r'(<meta name="facts-sha256" content=")[0-9a-f]{64}', r"\g<1>" + render.fx.sha256(text), page), encoding="utf-8")
    a = tmp_path / "a.md"
    a.write_text(analysis_text(doc), encoding="utf-8")
    assert run_render(tmp_path, "--analysis", str(a)) == 0
