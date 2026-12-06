import json
import subprocess
from pathlib import Path

from conftest import FIXTURES
from stock_report.cli import main
from test_cli import run, wide_net

VALID = FIXTURES / "ai" / "analysis_valid.md"
RECORDS = Path("records/advice.jsonl")


def render_ok(tmp_path, analysis=VALID) -> int:
    assert run(tmp_path, wide_net(), "2330") == 0
    return main(["render", "2330", "--analysis", str(analysis)])


def lines() -> list[dict]:
    return [json.loads(x) for x in RECORDS.read_text().splitlines()]


def test_two_records_written(tmp_path):
    assert not Path("records").exists()  # 首次寫入時自動建立目錄
    assert render_ok(tmp_path) == 0
    recs = lines()
    assert [r["horizon"] for r in recs] == ["short", "long"]
    short = recs[0]
    facts = json.loads(Path("reports/2330_2026-12-04.facts.json").read_text())["facts"]
    assert short["invalidations"] == [{"op": "close_below", "key": "ma.20", "value": facts["ma.20"]["value"]}]
    assert short["period"] == {"count": 10, "unit": "trading_days"}
    assert short["base_close"] == facts["price.close"]["value"]
    assert short["direction"] == "偏多" and short["model"] == "claude-opus-5-5"
    assert [k["key"] for k in short["key_levels"]] == ["ma.20", "high.60"]
    assert set(short) == {
        "id", "code", "base_date", "horizon", "direction", "base_close", "invalidations", "period", "key_levels",
        "model", "generated_at", "rendered_at", "report", "schema_version",
    }


def test_insufficient_long_writes_short_only(tmp_path):
    text = VALID.read_text()
    start, end = text.index("## 長期建議"), text.index("## 新聞與事件")
    alt = tmp_path / "a.md"
    alt.write_text(text[:start] + "## 長期建議\n\n資料不足，無法評估：財報不足 4 季\n\n" + text[end:])
    assert render_ok(tmp_path, alt) == 0
    assert [r["horizon"] for r in lines()] == ["short"]


def test_failed_render_writes_nothing(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_text(VALID.read_text().replace("偏多\n", "強力買進\n", 1))
    assert render_ok(tmp_path, bad) == 4
    assert not RECORDS.exists()


def test_rerender_keeps_all(tmp_path):
    render_ok(tmp_path)
    main(["render", "2330", "--analysis", str(VALID)])
    assert len(lines()) == 4


def test_records_ignored_by_git():
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run(["git", "check-ignore", "records/advice.jsonl"], cwd=root, capture_output=True, text=True)
    assert out.returncode == 0
