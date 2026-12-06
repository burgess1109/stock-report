import pytest

from conftest import FIXTURES
from report_helpers import FUBON, NANYA, NOW, sample_input
from stock_report.ai.analysis import check
from stock_report.ai.facts import build_facts
from stock_report.report.builder import build_context

VALID = (FIXTURES / "ai" / "analysis_valid.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def facts() -> dict:
    return build_facts(build_context(sample_input(company=NANYA)), "2408", "南亞科", "r.html", NOW)["facts"]


def messages(text, facts):
    return [str(i) for i in check(text, facts).issues]


def replace(old, new, text=VALID):
    assert old in text, old
    return text.replace(old, new, 1)


def test_valid_passes(facts):
    r = check(VALID, facts)
    assert r.issues == [], [str(i) for i in r.issues]
    short, long = r.parsed.advice
    assert (short.horizon, short.direction, short.period) == ("short", "偏多", (10, "trading_days"))
    assert short.invalidations == [("close_below", "ma.20")]
    assert short.key_levels == ["ma.20", "high.60"]
    assert (long.direction, long.period) == ("偏多", (6, "months"))
    assert r.parsed.meta["model"] == "claude-opus-5-5"


# ---- 3.1 結構 ----


def test_structure_missing_invalidation(facts):
    text = replace("### 失效條件\n- 收盤跌破 {{ma.20}}，代表月線失守。\n\n", "")
    assert any("短期分析缺少段落：失效條件" in m for m in messages(text, facts))


def test_structure_missing_front_matter(facts):
    text = VALID.split("---\n", 2)[2]
    assert any("front matter" in m for m in messages(text, facts))


def test_structure_section_order(facts):
    text = replace("## 長期建議", "## 長期看法")
    assert any("段落必須依序為" in m for m in messages(text, facts))


def test_insufficient_long_term(facts):
    start = VALID.index("## 長期建議")
    end = VALID.index("## 新聞與事件")
    text = VALID[:start] + "## 長期建議\n\n資料不足，無法評估：財報不足 4 季\n\n" + VALID[end:]
    r = check(text, facts)
    assert r.issues == [], [str(i) for i in r.issues]
    assert [a.horizon for a in r.parsed.advice] == ["short"]
    assert r.parsed.long_insufficient.startswith("資料不足，無法評估")


# ---- 3.2 代號與裸數字 ----


def test_keys_invalid(facts):
    text = replace("{{ma.20}}，日 KD", "{{ma.30}}，日 KD")
    assert any("無效代號：ma.30" in m for m in messages(text, facts))


def test_keys_null_value_allowed(facts):
    facts = dict(facts, **{"ma.240": {"value": None, "unit": "元", "date": None, "source": "x", "note": "資料不足 240 個交易日"}})
    text = replace("負債比率 {{fin.debt_ratio}}", "負債比率 {{fin.debt_ratio}}，年線 {{ma.240}}")
    assert messages(text, facts) == []


def test_numbers_bare(facts):
    text = replace("站上月線 {{ma.20}}", "站上月線約 2222 元")
    msgs = messages(text, facts)
    assert any("數字必須以代號引用" in m and "2222" in m for m in msgs)


def test_numbers_news_line_allowed(facts):
    assert not any("數字必須以代號引用" in m for m in messages(VALID, facts))  # 毛利率指引 70% [2]、產能 4 萬片 [1]


@pytest.mark.parametrize("ok", ["近 20 日走勢", "2026-12-10 公布", "2026 Q3 財報", "MA20 與 RSI6", "持續 5 個交易日", "11 月營收公布前"])
def test_numbers_allowed_forms(facts, ok):
    text = replace("景氣循環股，評價可能隨報價回落。", f"{ok}，評價可能隨報價回落。")
    assert not any("數字必須以代號引用" in m for m in messages(text, facts))


# ---- 3.3 方向、失效條件、適用期間 ----


def test_direction_not_allowed(facts):
    text = replace("### 方向\n偏多", "### 方向\n強力買進")
    assert any("短期方向只能是偏多、偏空、盤整觀察" in m for m in messages(text, facts))


def test_long_direction_set(facts):
    text = replace("### 方向\n偏多", "### 方向\n中性")  # 中性不是短期允許值
    assert any("短期方向只能是" in m for m in messages(text, facts))


def test_invalidation_format(facts):
    text = replace("- 收盤跌破 {{ma.20}}，代表月線失守。", "- 跌破月線就出場")
    assert any("失效條件須寫成" in m for m in messages(text, facts))


def test_invalidation_empty(facts):
    text = replace("- 收盤跌破 {{low.240}}\n", "")
    msgs = messages(text, facts)
    assert any("長期建議缺少失效條件" in m for m in msgs)
    assert all(m.startswith("第 ") for m in msgs)  # 都附行號


def test_invalidation_must_be_price(facts):
    text = replace("- 收盤跌破 {{low.240}}", "- 收盤跌破 {{val.per}}")
    assert any("失效條件須引用價位代號" in m for m in messages(text, facts))


def test_period_format(facts):
    text = replace("10 個交易日", "兩週左右")
    assert any("短期適用期間須寫成「N 個交易日」" in m for m in messages(text, facts))


# ---- 3.4 用語、新聞 ----


def test_wording_support_without_basis(facts):
    text = replace("景氣循環股，評價可能隨報價回落。", "下方有強力支撐。")
    assert any("支撐、壓力必須引用價位代號" in m for m in messages(text, facts))


def test_wording_guarantee(facts):
    text = replace("景氣循環股，評價可能隨報價回落。", "這檔一定會漲。")
    assert any("禁止的保證性用語：一定會" in m for m in messages(text, facts))


def test_wording_target_price_needs_val(facts):
    text = replace("景氣循環股，評價可能隨報價回落。", "目標價看高一線。")
    assert any("目標價只能以情境呈現" in m for m in messages(text, facts))


def test_news_missing_url(facts):
    text = replace("｜https://example.com/news/1｜2026-12-01", "｜2026-12-01")
    assert any("新聞 [1] 缺少網址" in m for m in messages(text, facts))


def test_news_unknown_reference(facts):
    text = replace("記憶體報價回升 [1]", "營收創新高 [5]")
    assert any("引用不存在的新聞：[5]" in m for m in messages(text, facts))


def test_news_number_replacing_fact(facts):
    text = replace("記憶體報價回升 [1]", "11 月營收年增 365% [1]")
    msgs = messages(text, facts)
    assert any("facts.json 已有此類資料（營收）" in m and "revenue.*" in m for m in msgs)


def test_news_number_forward_guidance_allowed(facts):
    assert not any("facts.json 已有此類資料" in m for m in messages(VALID, facts))


# ---- 3.5 一次列出 ----


def test_multiple_issues_listed_with_lines(facts):
    text = replace("{{ma.20}}，日 KD", "{{ma.30}}，日 KD")
    text = replace("景氣循環股，評價可能隨報價回落。", "穩賺不賠。", text)
    issues = check(text, facts).issues
    msgs = [str(i) for i in issues]
    assert any("無效代號：ma.30" in m for m in msgs) and any("穩賺" in m for m in msgs)
    assert all(i.line > 0 for i in issues)
    assert [i.line for i in issues] == sorted(i.line for i in issues)


def test_financial_company_facts_ok():
    facts = build_facts(build_context(sample_input(company=FUBON)), "2881", "富邦金", "r.html", NOW)["facts"]
    assert check(VALID, facts).issues == []  # 引用的代號在金融業也存在（值可能為 null）



def test_invalidation_key_without_value(facts):
    missing = {**facts, "ma.20": {**facts["ma.20"], "value": None, "note": "資料不足 20 個交易日"}}
    assert any("失效條件引用的 ma.20 沒有數值（資料不足 20 個交易日）" in m for m in messages(VALID, missing))


def test_invalidation_key_must_be_price_level(facts):
    text = replace("- 收盤跌破 {{ma.20}}", "- 收盤跌破 {{div.latest.cash}}")
    assert any("失效條件須引用價位代號" in m and "div.latest.cash" in m for m in messages(text, facts))


def test_facts_generated_at_mismatch(facts):
    issues = [str(i) for i in check(VALID, facts, "2026-12-05T22:00:00+08:00").issues]
    assert any("facts_generated_at" in m and "不一致" in m for m in issues)
    assert check(VALID, facts, "2026-12-04T22:00:00+08:00").ok


def test_facts_generated_at_required(facts):
    text = replace("facts_generated_at: 2026-12-04T22:00:00+08:00\n", "")
    assert any("front matter 缺少 facts_generated_at" in m for m in messages(text, facts))


def test_forward_wording_does_not_exempt_price(facts):
    text = replace("### 關鍵價位\n", "### 關鍵價位\n- 法人預期股價 1500 元 [1]。\n")
    assert any("股價" in m for m in messages(text, facts))


def test_forward_wording_exempts_operating_guidance(facts):
    text = replace("### 關鍵價位\n", "### 關鍵價位\n- 公司財測指引毛利率 55% [1]。\n")
    assert not any("毛利率" in m for m in messages(text, facts))


def test_duplicate_news_number(facts):
    first = next(line for line in VALID.splitlines() if line.startswith("[1] "))
    assert any("新聞編號重複：[1]" in m for m in messages(VALID.rstrip("\n") + "\n" + first + "\n", facts))


@pytest.mark.parametrize("phrase", ["EPS30 元的水準", "EPS30 水準", "roe25 偏高", "XYZ30 億元"])
def test_number_attached_to_letters_rejected(facts, phrase):
    text = replace("### 關鍵價位\n", f"### 關鍵價位\n- {phrase}。\n")
    assert any("數字必須以代號引用" in m for m in messages(text, facts))


@pytest.mark.parametrize("phrase", ["DDR5 需求回溫", "HBM3E 出貨", "MA20 為月線", "LPDDR5X 滲透率提升"])
def test_identifier_names_allowed(facts, phrase):
    text = replace("### 關鍵價位\n", f"### 關鍵價位\n- {phrase}。\n")
    assert not any("數字必須以代號引用" in m for m in messages(text, facts))
