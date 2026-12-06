import re
from pathlib import Path

import pytest

from report_helpers import FUBON, NANYA, NOW, sample_input
from stock_report.ai import facts as fx
from stock_report.report.builder import build_context

ROOT = Path(__file__).resolve().parents[1]
CODE_GROUPS = ("價格與技術面代號", "籌碼面代號", "基本面與評價代號", "市場對照代號")


def spec_text() -> str:
    """ai-analysis 規格：archive 前在 change 目錄，之後在主規格。"""
    for p in [ROOT / "openspec/specs/ai-analysis/spec.md", *sorted(ROOT.glob("openspec/changes/**/specs/ai-analysis/spec.md"))]:
        if p.exists():
            return p.read_text(encoding="utf-8")
    pytest.skip("找不到 ai-analysis 規格")


def spec_keys() -> set[str]:
    """解析規格四個代號群組的表格：反引號內是樣板，「x = a、b」定義展開值（同一個需求內共用）。"""
    text = spec_text()
    keys = set()
    for group in CODE_GROUPS:
        block = re.search(rf"### Requirement: {group}\n(.*?)(?=\n### Requirement:|\Z)", text, re.S).group(1)
        variables: dict[str, tuple[str, ...]] = {}
        for line in block.splitlines():
            if not line.startswith("| `"):
                continue
            cell = line.split("|")[1]
            for name, values in re.findall(r"(\w+) = ([\w、]+)", cell):
                variables[name] = tuple(values.split("、"))
            for pattern in re.findall(r"`([^`]+)`", cell):
                if pattern.startswith("peer."):
                    continue  # 同業代號依報告中的公司而定
                keys.update(fx.expand(pattern, variables))
    return keys


def test_fact_keys_match_spec():
    assert set(fx.static_fact_keys()) == spec_keys()
    assert len(fx.static_fact_keys()) == len(set(fx.static_fact_keys()))


@pytest.fixture(scope="module")
def facts_2408() -> dict:
    return fx.build_facts(build_context(sample_input(company=NANYA)), "2408", "南亞科", "2408.html", NOW)


@pytest.fixture(scope="module")
def facts_2881() -> dict:
    return fx.build_facts(build_context(sample_input(company=FUBON)), "2881", "富邦金", "2881.html", NOW)


def test_header(facts_2408):
    assert facts_2408["schema_version"] == 1
    assert facts_2408["code"] == "2408" and facts_2408["base_date"] == "2026-12-04"


def test_every_static_key_present(facts_2408, facts_2881):
    for f in (facts_2408, facts_2881):
        assert set(fx.static_fact_keys()) <= set(f["facts"])
        for k, v in f["facts"].items():
            assert set(v) == {"value", "unit", "date", "source", "note"}, k
            assert v["value"] is not None or v["note"], k  # 缺值必附原因


def test_values_match_report(facts_2408):
    f = facts_2408["facts"]
    assert f["ma.20"]["unit"] == "元" and f["ma.20"]["source"] == "臺灣證券交易所 STOCK_DAY"
    assert f["vp.1.low"]["value"] == 85.66
    assert f["inst.trust.streak"]["value"] == -4
    assert f["val.per.pct_10y"]["unit"] == "%"
    assert f["peer.2330.per"]["value"] == 23.0
    assert f["peer.2408.market_cap"]["note"] == "推估"


def test_financial_not_applicable(facts_2881):
    g = facts_2881["facts"]["fin.ttm.gross_margin"]
    assert g["value"] is None and g["note"] == "不適用（金融保險業財報結構不同）"


def test_no_advice_words_in_notes(facts_2408):
    for k, v in facts_2408["facts"].items():
        assert "支撐" not in (v["note"] or "") and "壓力" not in (v["note"] or ""), k


@pytest.mark.parametrize(
    "fact,text",
    [
        ({"value": 2222.25, "unit": "元"}, "2,222.25 元"),
        ({"value": 3.77, "unit": "%"}, "3.77%"),
        ({"value": 92889, "unit": "張"}, "92,889 張"),
        ({"value": None, "unit": "元", "note": "資料不足 240 個交易日"}, "—（資料不足 240 個交易日）"),
        ({"value": "2026-11-13", "unit": "日期"}, "2026-11-13"),
    ],
)
def test_format_value(fact, text):
    assert fx.format_value(fact) == text


def test_dumps_stable(facts_2408):
    assert fx.sha256(fx.dumps(facts_2408)) == fx.sha256(fx.dumps(dict(reversed(list(facts_2408.items())))))


def test_format_year_without_thousands_separator():
    assert fx.format_value({"value": 2025, "unit": "年", "note": None}) == "2025 年"
