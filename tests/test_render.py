import re
from pathlib import Path

import pytest

from conftest import FIXTURES
from stock_report.ai import render as r
from stock_report.cli import main
from stock_report.report.builder import DISCLAIMER
from test_cli import run, wide_net

VALID = FIXTURES / "ai" / "analysis_valid.md"
SECTIONS_AI = [
    "title", "basic", "aishort", "ailong", "ainews", "price", "reference", "market", "institutional", "foreign",
    "margin", "sbl", "revenue", "financial", "valuation", "peers", "dividend", "appendix",
]


@pytest.fixture
def report(tmp_path) -> Path:
    """conftest 已把工作目錄切到 tmp_path；以 CLI 產生 reports/2330_2026-12-04.html 與 facts.json。"""
    assert run(tmp_path, wide_net(), "2330") == 0
    return Path("reports/2330_2026-12-04.html")


def render_cli(*args) -> int:
    return main(["render", *args])


def test_merge(report, capsys):
    assert render_cli("2330", "--analysis", str(VALID)) == 0  # conftest 封鎖網路：成功即代表沒有發出請求
    out = Path("reports/2330_2026-12-04_ai.html")
    html = out.read_text()
    assert re.findall(r'<section data-section="([a-z]+)">', html) == SECTIONS_AI
    assert report.read_text().count("data-section=\"aishort\"") == 0  # 原報告不變
    assert f"報告：{out}" in capsys.readouterr().out


def test_labels_and_disclaimer(report):
    render_cli("2330", "--analysis", str(VALID))
    html = Path("reports/2330_2026-12-04_ai.html").read_text()
    for sec in ("aishort", "ailong", "ainews"):
        block = re.search(rf'<section data-section="{sec}">(.*?)</section>', html, re.S).group(1)
        assert "AI 生成｜模型：claude-opus-5-5｜產生時間：2026-12-06T10:00:00+08:00" in block
    assert html.count(r.AI_DISCLAIMER) == 2 and DISCLAIMER not in html
    assert "《證券投資信託及顧問法》" in html


def test_values_substituted_with_dates(report):
    import json

    render_cli("2330", "--analysis", str(VALID))
    html = Path("reports/2330_2026-12-04_ai.html").read_text()
    facts = json.loads(Path("reports/2330_2026-12-04.facts.json").read_text())["facts"]
    ma20 = facts["ma.20"]["value"]
    # 與報告基準日相同的數值不逐一標日期，由區塊開頭統一說明；日期放在滑鼠提示中
    assert f"{ma20:,.2f} 元</span>" in html
    assert f"{ma20:,.2f} 元</span><span class=\"fact-date\">" not in html
    assert "以下數值除另列日期者外，均為報告基準日 2026-12-04 的資料" in html
    assert "ma.20｜來源：臺灣證券交易所 STOCK_DAY｜資料日期：2026-12-04" in html
    # 資料日期不同（財報季度）：數值旁不標日期，加虛線底線；日期列在區塊開頭一次，滑鼠提示也有
    roe = facts["fin.ttm.roe"]
    assert "fact-date" not in html
    assert f'<span class="fact fact-other-date" title="fin.ttm.roe｜來源：' in html
    assert f"資料日期：{roe['date']}" in html
    assert "{{" not in html


def section_text(html: str, sec: str) -> str:
    return re.search(rf'<section data-section="{sec}">(.*?)</section>', html, re.S).group(1)


def test_other_dates_listed_once_per_section(report):
    """長期建議引用財報數值：日期只在區塊開頭列一次；短期分析只有基準日的數值，不列其他日期。"""
    import json

    render_cli("2330", "--analysis", str(VALID))
    html = Path("reports/2330_2026-12-04_ai.html").read_text()
    facts = json.loads(Path("reports/2330_2026-12-04.facts.json").read_text())["facts"]
    quarter = facts["fin.ttm.roe"]["date"]
    long_block = section_text(html, "ailong")
    assert long_block.count(quarter) == long_block.count("資料日期：" + quarter) + 1  # 開頭說明一次，其餘只在滑鼠提示
    assert f"近 4 季財報、季末財務結構為 {quarter}" in long_block
    short_block = section_text(html, "aishort")
    assert "其他資料日期" not in short_block
    assert "fact-other-date" not in short_block


def test_other_dates_grouping():
    facts = {
        "fin.ttm.roe": {"date": "2026-09-30"},
        "fin.ttm.gross_margin": {"date": "2026-09-30"},
        "fin.debt_ratio": {"date": "2026-09-30"},
        "revenue.yoy": {"date": "2026-10"},
        "peer.2330.revenue_yoy": {"date": "2026-11"},
        "peer.2330.roe": {"date": "2026-09-30"},
        "ma.20": {"date": "2026-12-04"},
        "unknown.key": {"date": "2026-08-01"},
        "s.1301.ocf_to_profit": {"date": "2026-09-30"},
    }
    rows = [(1, "{{fin.ttm.roe}} {{ma.20}} {{revenue.yoy}}"), (2, "{{fin.ttm.gross_margin}} {{fin.debt_ratio}}"),
            (3, "{{peer.2330.roe}} {{peer.2330.revenue_yoy}} {{unknown.key}}"), (4, "{{s.1301.ocf_to_profit}}")]
    assert r.other_dates(rows, facts, "2026-12-04") == {
        "2026-08-01": ["unknown.key"],
        "2026-09-30": ["近 4 季財報", "季末財務結構", "同業財報"],  # s.1301.ocf_to_profit 併入「近 4 季財報」
        "2026-10": ["月營收"],
        "2026-11": ["同業月營收"],
    }
    note = r._date_note("2026-12-04", {"2026-09-30": ["近 4 季財報"], "2026-10": ["月營收"]})
    assert "近 4 季財報為 2026-09-30；月營收為 2026-10" in note
    assert "其他資料日期" not in r._date_note("2026-12-04", {})


def test_no_external_resources_except_news_links(report):
    render_cli("2330", "--analysis", str(VALID))
    html = Path("reports/2330_2026-12-04_ai.html").read_text()
    assert not re.search(r"<script[^>]*\bsrc=|<link[^>]*\bhref=|<img[^>]*\bsrc=|url\(", html, re.I)
    links = re.findall(r'<a href="(https?://[^"]+)"', html)
    assert links == ["https://example.com/news/1", "https://example.com/news/2"]


def test_facts_modified(report, capsys):
    p = Path("reports/2330_2026-12-04.facts.json")
    p.write_text(p.read_text().replace('"schema_version": 1', '"schema_version": 1 '))
    assert render_cli("2330", "--analysis", str(VALID)) == 1
    assert "facts.json 與報告不一致，請重新執行 stock-report 2330" in capsys.readouterr().err


def test_report_not_found(tmp_path, capsys):
    assert render_cli("2408", "--analysis", str(VALID)) == 1
    assert "請先執行 stock-report 2408" in capsys.readouterr().err


def test_analysis_fails_exit_4(report, tmp_path, capsys):
    bad = tmp_path / "bad.md"
    bad.write_text(VALID.read_text().replace("{{ma.20}}，日 KD", "{{ma.30}}，日 KD").replace("景氣循環股", "穩賺的景氣循環股"))
    assert render_cli("2330", "--analysis", str(bad)) == 4
    err = capsys.readouterr().err
    assert "無效代號：ma.30" in err and "穩賺" in err
    assert not Path("reports/2330_2026-12-04_ai.html").exists()
    assert not Path("records/advice.jsonl").exists()


def test_find_latest_report(tmp_path):
    d = tmp_path / "rep"
    d.mkdir()
    for name in ("2330_2026-12-03.html", "2330_2026-12-04.html", "2330_2026-12-04_ai.html", "23301_2026-12-05.html"):
        (d / name).write_text("")
    assert r.find_report("2330", d).name == "2330_2026-12-04.html"


def test_legacy_usage_unchanged(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_analysis_for_other_facts_rejected(report, tmp_path, capsys):
    stale = tmp_path / "stale.md"
    stale.write_text(VALID.read_text().replace("facts_generated_at: 2026-12-04T22:00:00+08:00", "facts_generated_at: 2026-12-03T22:00:00+08:00"))
    assert render_cli("2330", "--analysis", str(stale)) == 4
    assert "facts_generated_at" in capsys.readouterr().err
    assert not Path("records/advice.jsonl").exists()


def test_disclaimer_count_checked(report, capsys):
    report.write_text(report.read_text().replace('<p class="disclaimer">', '<p class="x">', 1))
    # facts.json 的雜湊只綁定 facts 內容，不受報告其他部分影響
    assert render_cli("2330", "--analysis", str(VALID)) == 1
    assert "免責聲明應有 2 處，實際找到 1 處" in capsys.readouterr().err


def test_corrupt_records_one_line_error(report, capsys):
    Path("records").mkdir()
    Path("records/advice.jsonl").write_text('{"code": "2330", "base_')
    assert main(["review"]) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err and len(err.strip().splitlines()) == 1
