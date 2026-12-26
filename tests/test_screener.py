"""全市場篩選的計算：範圍、初篩、中位數、相對估值、第二段指標、分數與排序。"""

from datetime import date

import pandas as pd
import pytest

from finmind_helpers import fixture_for
from stock_report.data.finmind import BALANCE, CASH_FLOW, INCOME, NORMALIZERS, PER, REVENUE
from stock_report.data.twse import ListedCompany, _parse_listing
from stock_report.metrics import financial_statements, fundamentals
from stock_report.metrics import screener as s
from twse_helpers import load_fixture

BASE = date(2026, 12, 4)
D = [date(2026, 12, 4), date(2026, 12, 3)]


def comp(code, industry="24", name=None):
    return ListedCompany(code, name or f"公司{code}", "半導體業" if industry == "24" else f"產業{industry}", None, None, industry, 1000)


def frames(rows):
    """rows：[(代號, 本益比, 股價淨值比, 營業利益, 每日成交股數)]；營業利益為 "absent" 時不列入損益表。

    每日成交金額為成交股數 × 100 元。
    """
    val = pd.DataFrame([(c, per, pbr) for c, per, pbr, _, _ in rows], columns=["code", "per", "pbr"])
    inc = pd.DataFrame(
        [(c, 2026, 3, op) for c, _, _, op, _ in rows if op != "absent"], columns=["code", "year", "quarter", "operating_income"]
    )
    turnover = {d: {c: v * 100 for c, _, _, _, v in rows} for d in D}
    return val, inc, turnover


def run_stage1(companies, rows):
    val, inc, turnover = frames(rows)
    return s.stage1(s.Universe(companies, {}), val, inc, turnover)


def run_turnover(daily: list[dict[str, int]]):
    """單一公司 1 的 20 日成交金額；daily 為每日 {代號: 元}。"""
    val, inc, _ = frames([("1", 10, 1, 100, 0)])
    days = [date(2026, 11, i) for i in range(1, len(daily) + 1)]
    return s.stage1(s.Universe([comp("1")], {}), val, inc, dict(zip(days, daily))).rows[0]


# ---- 3.1 範圍 ----


def test_universe_excludes_financial_and_dr():
    listing = {c.code: c for c in [comp("2330"), comp("2881", "17"), comp("2882", "17"), comp("9105", "91"), comp("1101", "01")]}
    u = s.universe(listing)
    assert [c.code for c in u.companies] == ["1101", "2330"]
    assert u.excluded == {"17": 2, "91": 1}


def test_universe_real_listing():
    listing = _parse_listing(load_fixture("listing_24_17.json"))
    u = s.universe(listing)
    assert all(c.industry_code == "24" for c in u.companies)
    assert u.excluded["17"] == sum(c.industry_code == "17" for c in listing.values())


# ---- 3.2 排除條件 ----


def test_low_turnover_3m():
    r = run_turnover([{"1": 3_000_000}] * 20)
    assert r.turnover_median == 3_000_000 and r.excluded == s.LOW_TURNOVER


def test_turnover_spike_does_not_lift_median():
    r = run_turnover([{"1": 500_000}] * 19 + [{"1": 300_000_000}])
    assert r.turnover_median == 500_000 and r.excluded == s.LOW_TURNOVER


def test_turnover_high_price_few_lots_passes():
    r = run_turnover([{"1": 45_000_000 + i} for i in range(20)])  # 高價股：成交張數少，成交金額足夠
    assert r.excluded != s.LOW_TURNOVER


def test_turnover_suspended_days_count_as_zero():
    r = run_turnover([{}, {}] + [{"1": 15_000_000}] * 18)  # 2 日不在表中
    assert r.turnover_median == 15_000_000 and r.excluded != s.LOW_TURNOVER


def test_turnover_median_is_average_of_10th_and_11th():
    r = run_turnover([{"1": 9_000_000}] * 10 + [{"1": 11_000_001}] * 10)
    assert r.turnover_median == 10_000_000.5 and r.excluded != s.LOW_TURNOVER


def test_turnover_only_first_reason_recorded():
    s1 = run_stage1([comp("1")], [("1", None, 1, 100, 0)])  # 本益比空白且成交金額不足
    assert s1.rows[0].excluded == s.NO_PER
    assert s1.count(s.NO_PER) == 1 and s1.count(s.LOW_TURNOVER) == 0


def test_nonpositive_per_is_no_per():
    s1 = run_stage1([comp("1")], [("1", 0, 1, 100, 10**6)])
    assert s1.rows[0].excluded == s.NO_PER


def test_median_zero_pbr_is_no_pbr_but_in_per_population():
    rows = [("1", 8.5, 0.0, 100, 10**6), ("2", 10, 1.0, 100, 10**6), ("3", 12, 1.2, 100, 10**6),
            ("4", 14, 1.4, 100, 10**6), ("5", 16, 1.6, 100, 10**6), ("6", 18, 1.8, 100, 10**6)]
    s1 = run_stage1([comp(c) for c, *_ in rows], rows)
    assert s1.rows[0].excluded == s.NO_PBR and s1.rows[0].rel_val is None
    m = s1.medians["24"]
    assert (m.pbr_size, m.pbr) == (5, 1.4)
    assert (m.per_size, m.per) == (6, 13)


def test_blank_operating_income_is_its_own_reason():
    s1 = run_stage1([comp("1")], [("1", 10, 1, None, 10**6)])
    assert s1.rows[0].excluded == s.NO_OPERATING_INCOME
    assert s1.count(s.OPERATING_LOSS) == 0


def test_operating_loss_and_absent_income():
    s1 = run_stage1([comp("1"), comp("2207", "12")], [("1", 10, 1, -5, 10**6), ("2207", 10, 1, "absent", 10**6)])
    assert s1.rows[0].excluded == s.OPERATING_LOSS
    assert s1.rows[1].excluded == s.NO_INCOME


# ---- 3.3 中位數、估值條件、相對估值 ----


def test_median_even_count():
    pers = [8, 10, 12, 14, 20, 30]
    s1 = run_stage1([comp(str(i)) for i in range(6)], [(str(i), p, 1, 100, 10**6) for i, p in enumerate(pers)])
    assert s1.medians["24"].per == 13 and not s1.medians["24"].per_fallback


def test_median_population_includes_low_turnover_but_not_no_per():
    rows = [("1", 8, 1, 100, 0), ("2", 10, 1, 100, 10**6), ("3", 12, 1, 100, 10**6), ("4", 14, 1, -1, 10**6),
            ("5", 20, 1, 100, 10**6), ("6", None, 0.8, 100, 10**6)]
    s1 = run_stage1([comp(c) for c, *_ in rows], rows)
    m = s1.medians["24"]
    assert (m.per_size, m.per) == (5, 12)
    assert m.pbr_size == 6  # 本益比空白、股價淨值比 0.80 的公司仍納入股價淨值比母體


def test_median_small_population_falls_back_per_metric():
    big = [(str(i), 10 + i, 1 + i / 10, 100, 10**6) for i in range(6)]
    small = [("g1", 5, 0.5, 100, 10**6), ("g2", 30, 3, 100, 10**6), ("g3", 40, 4, 100, 10**6), ("g4", 50, 5, 100, 10**6),
             ("g5", None, 6, 100, 10**6)]  # 本益比 4 家、股價淨值比 5 家
    companies = [comp(c) for c, *_ in big] + [comp(c, "08") for c, *_ in small]
    s1 = run_stage1(companies, big + small)
    m = s1.medians["08"]
    assert m.per_fallback and m.per_size == 4 and m.per == s1.market.per
    assert not m.pbr_fallback and m.pbr == 4
    assert s1.fallback_industries == [("產業08", "本益比", 4)]


def test_rel_val():
    # 產業中位數本益比 20、股價淨值比 1.5：5 家，取中間值
    rows = [("1", 10, 0.9, 100, 10**6), ("2", 15, 1.2, 100, 10**6), ("3", 20, 1.5, 100, 10**6),
            ("4", 25, 2.0, 100, 10**6), ("5", 30, 2.5, 100, 10**6)]
    s1 = run_stage1([comp(c) for c, *_ in rows], rows)
    r = s1.rows[0]
    assert (r.per_median, r.pbr_median) == (20, 1.5)
    assert (r.rel_val, r.rel_val_avg) == (0.6, 0.55)


def test_rel_val_one_very_low_ratio_does_not_compensate():
    # 甲：0.10 與 0.99；乙：0.60 與 0.60（中位數本益比 10、股價淨值比 1）
    rows = [("a", 1, 0.99, 100, 10**6), ("b", 6, 0.6, 100, 10**6), ("3", 10, 1, 100, 10**6),
            ("4", 20, 2, 100, 10**6), ("5", 30, 3, 100, 10**6)]
    s1 = run_stage1([comp(c) for c, *_ in rows], rows)
    a, b = s1.rows[0], s1.rows[1]
    assert (a.rel_val, b.rel_val) == (0.99, 0.6)
    assert [r.code for r in s.ordered(s1)] == ["b", "a"]


def test_only_one_below_median_not_cheap():
    rows = [("1", 10, 1.8, 100, 10**6), ("2", 15, 1.2, 100, 10**6), ("3", 20, 1.5, 100, 10**6),
            ("4", 25, 2.0, 100, 10**6), ("5", 30, 2.5, 100, 10**6)]
    s1 = run_stage1([comp(c) for c, *_ in rows], rows)
    assert s1.rows[0].excluded == s.NOT_CHEAP and s1.rows[0].rel_val is None


# ---- 3.4 第二段候選 ----


def row(code, rel_val, rel_val_avg):
    return s.Stage1Row(code, "", "24", "", 1, 1, 1000, 1e8, 1, None, rel_val=rel_val, rel_val_avg=rel_val_avg)


def test_rel_val_order_ties_by_average_then_code():
    rows = [row("0003", 0.9, 0.895), row("0002", 0.9, 0.7), row("0001", 0.9, 0.7), row("0004", 0.5, 0.5)]
    s1 = s.Stage1(rows, {}, s.Median(None, None, 0, 0), 20)
    assert [r.code for r in s.ordered(s1)] == ["0004", "0001", "0002", "0003"]


# ---- 1.x 第二段指標 ----


def load(dataset, code):
    return NORMALIZERS[dataset](fixture_for(dataset, code)["data"])


def test_metrics_cash_flow_missing_reason():
    """現金流量表缺最新幾季時，未評分原因寫明現金流量表不足 4 季，而不是籠統的資料不足。"""
    per, inc, bal, rev = load(PER, "2408"), load(INCOME, "2408"), load(BALANCE, "2408"), load(REVENUE, "2330")
    cf = load(CASH_FLOW, "2408")
    cf = cf[cf["date"] < cf["date"].max()]
    m = s.stage2_metrics(per, inc, bal, cf, rev, BASE)
    assert m.ocf is None and m.operating_income is not None and m.net_income is not None
    r = s.score(m, BASE)
    assert (r.status, r.reason) == (s.UNSCORED, "近 4 季營業現金流缺值（現金流量表不足 4 季）")


def test_metrics_match_stock_report_formulas():
    per, inc, bal, cf, rev = load(PER, "2408"), load(INCOME, "2408"), load(BALANCE, "2408"), load(CASH_FLOW, "2408"), load(REVENUE, "2330")
    m = s.stage2_metrics(per, inc, bal, cf, rev, BASE)
    q = financial_statements.quarterly(inc, bal, cf)
    t = financial_statements.ttm(q)
    assert (m.roe, m.gross_margin, m.operating_margin) == (
        t.profitability.roe, t.profitability.gross_margin, t.profitability.operating_margin
    )
    assert m.ocf == t.ocf and m.ocf_to_profit == round(t.ocf / max(m.operating_income, m.net_income), 2)
    assert m.fcf == t.fcf and m.debt_ratio == financial_statements.structure(q, t.end_date).debt_ratio
    assert m.operating_income == financial_statements.quarters_total(q, "OperatingIncome", t.quarters)
    v = fundamentals.valuation(per, BASE)
    assert m.per_pct_10y == v["PER"]["10y"].percentile and m.pbr_pct_10y == v["PBR"]["10y"].percentile
    assert m.per_start == date(2016, 12, 5) and m.pbr_start == date(2016, 12, 5)
    window = per[per["date"].map(lambda d: date(2016, 12, 4) <= d <= BASE)]
    assert m.per_valid_days == int((window["PER"] > 0).sum()) and m.pbr_valid_days == int((window["PBR"] > 0).sum())
    assert m.quarter_end == date(2026, 9, 30) and m.gm_change is not None and m.opex_change is not None
    prior = financial_statements.ttm(q[q.index <= date(2025, 9, 30)])
    assert m.roe_change == round(t.profitability.roe - prior.profitability.roe, 2)
    roes = {r.year: r.profitability.roe for r in financial_statements.annual(q).rows}
    assert m.roe_3y_avg == round((roes[2023] + roes[2024] + roes[2025]) / 3, 2) and m.roe_years_used == 3
    assert m.roe_years_note is None
    assert m.roe_quality == min(m.roe, m.roe_3y_avg) and m.roe_gap == round(m.roe - m.roe_3y_avg, 2)


def statements(quarters: dict[date, tuple[float, float, float]], net=None):
    """quarters：{季末: (營收, 毛利, 營業利益)}；權益與現金流固定，讓近 4 季比率可算。net 為 {季末: 稅後淨利}，預設等於營業利益。"""
    net = net or {}
    inc = pd.DataFrame([
        {"date": d, "Revenue": r, "GrossProfit": g, "OperatingIncome": o, "NetIncome": net.get(d, o),
         "EquityAttributableToOwnersOfParent": net.get(d, o), "EPS": 1}
        for d, (r, g, o) in quarters.items()
    ])
    bal = pd.DataFrame([{"date": d, "TotalAssets": 1000, "Liabilities": 400, "EquityAttributableToOwnersOfParent": 500} for d in quarters])
    cf = pd.DataFrame([{"date": d, "CashFlowsFromOperatingActivities": 10 * (financial_statements.quarter_of(d)),
                        "PropertyAndPlantAndEquipment": 0, "CashBalancesEndOfPeriod": 0} for d in quarters])
    return inc, bal, cf


def qe(y, q):
    return financial_statements.quarter_end(y, q)


def eight_quarters(prior, latest):
    """前一年同期 4 季（2024 Q4～2025 Q3）與近 4 季（2025 Q4～2026 Q3）。"""
    qs = {qe(y, q): prior for y, q in [(2024, 4), (2025, 1), (2025, 2), (2025, 3)]}
    qs.update({qe(y, q): latest for y, q in [(2025, 4), (2026, 1), (2026, 2), (2026, 3)]})
    return qs


def metrics_for(qs, net=None):
    inc, bal, cf = statements(qs, net)
    return s.stage2_metrics(load(PER, "2408"), inc, bal, cf, load(REVENUE, "2330"), BASE)


def test_gross_margin_change():
    m = metrics_for(eight_quarters((100, 35, 10), (100, 32.5, 10)))
    assert m.gross_margin == 32.5 and m.gm_change == -2.5


def test_opex_change():
    # 近 4 季毛利率 32.50%、營業利益率 8.00%；前一年同期 32.50%、10.00%
    m = metrics_for(eight_quarters((100, 32.5, 10), (100, 32.5, 8)))
    assert (m.opex_ratio, m.opex_change) == (24.5, 2.0)


def test_opex_nonpositive_revenue():
    q = financial_statements.quarterly(*statements({qe(2026, 3): (0, 0, 0)})).loc[[qe(2026, 3)]]
    assert s.opex_ratio(q, [qe(2026, 3)]) is None


def test_six_quarters_change_missing():
    qs = {qe(y, q): (100, 30, 10) for y, q in [(2025, 2), (2025, 3), (2025, 4), (2026, 1), (2026, 2), (2026, 3)]}
    m = metrics_for(qs)
    assert m.gm_change is None and m.missing["gm_change"] == "財報不足 8 季"
    r = s.score(m, BASE)
    assert r.status == s.UNSCORED and r.reason == "毛利率變化缺值（財報不足 8 季）"


def rev_table(items):
    frame = pd.DataFrame([{"revenue_year": y, "revenue_month": mo, "revenue": v} for (y, mo), v in items.items()])
    return fundamentals.revenue_table(frame)


def test_revenue_3m():
    t = rev_table({(2026, 9): 100, (2026, 10): 110, (2026, 11): 120, (2025, 9): 100, (2025, 10): 100, (2025, 11): 100})
    assert s.revenue_3m_yoy(t) == (10.0, (2026, 11))


def test_revenue_3m_across_year():
    items = {(2026, 11): 100, (2026, 12): 100, (2027, 1): 100, (2025, 11): 50, (2025, 12): 50, (2026, 1): 100}
    assert s.revenue_3m_yoy(rev_table(items)) == (50.0, (2027, 1))


def test_revenue_3m_missing_month():
    t = rev_table({(2026, 9): 100, (2026, 11): 120, (2025, 9): 100, (2025, 10): 100, (2025, 11): 100})
    assert s.revenue_3m_yoy(t) == (None, (2026, 11))


def test_roe_years_q3_uses_previous_three():
    assert s.full_years(date(2026, 9, 30)) == [2025, 2024, 2023]
    assert s.full_years(date(2026, 12, 31)) == [2026, 2025, 2024]


def test_roe_years_two_years_uses_available_average():
    # 2023 Q4 只提供 2024 年 ROE 的期初權益；2023 年本身不齊全
    qs = {qe(2023, 4): (100, 30, 10)}
    qs.update({qe(y, q): (100, 30, 10) for y in (2024, 2025) for q in (1, 2, 3, 4)})
    qs.update({qe(2026, q): (100, 30, 10) for q in (1, 2, 3)})
    m = metrics_for(qs)
    roes = {r.year: r.profitability.roe for r in financial_statements.annual(financial_statements.quarterly(*statements(qs))).rows}
    assert m.roe_years_used == 2 and m.roe_3y_avg == round((roes[2024] + roes[2025]) / 2, 2)
    assert m.roe_quality == min(m.roe, m.roe_3y_avg) and m.roe_gap == round(m.roe - m.roe_3y_avg, 2)
    assert m.roe_years_note == "近 3 個完整年度只有 2 年，品質分數上限 50"


def test_roe_years_none_uses_ttm_only():
    qs = {qe(y, q): (100, 30, 10) for y, q in [(2025, 4), (2026, 1), (2026, 2), (2026, 3)]}
    m = metrics_for(qs)
    assert m.roe_years_used == 0 and m.roe_3y_avg is None and m.roe_quality == m.roe and m.roe_gap is None
    assert m.roe_years_note == "近 3 個完整年度只有 0 年，品質分數上限 50"
    assert {f.name: f for f in s.risk_flags(m)}["獲利高於長期水準"].status == s.UNKNOWN


def test_roe_years_gap_not_backfilled():
    # 2024 缺第二季：不改用 2022 遞補，以 2023、2025 平均
    qs = {qe(y, q): (100, 30, 10) for y in (2022, 2023, 2024, 2025) for q in (1, 2, 3, 4) if (y, q) != (2024, 2)}
    qs.update({qe(2026, q): (100, 30, 10) for q in (1, 2, 3)})
    m = metrics_for(qs)
    roes = {r.year: r.profitability.roe for r in financial_statements.annual(financial_statements.quarterly(*statements(qs))).rows}
    assert m.roe_years_used == 2 and m.roe_3y_avg == round((roes[2023] + roes[2025]) / 2, 2)


def test_ni_to_oi():
    # 近 4 季稅後淨利 30、營業利益 20 → 1.50
    qs = eight_quarters((100, 30, 5), (100, 30, 5))
    m = metrics_for(qs, {d: 7.5 for d in list(qs)[4:]})
    assert m.ni_to_oi == 1.5


# ---- 2.x 判斷順序與分數 ----


def metrics(**kw):
    base = dict(per_pct_10y=20.0, pbr_pct_10y=30.0, per_start=date(2016, 12, 5), pbr_start=date(2016, 12, 5),
                per_valid_days=2400, pbr_valid_days=2400, roe=14.0, roe_3y_avg=11.0, roe_years_used=3, roe_quality=11.0,
                ocf=1.2e9, ocf_to_profit=1.2, operating_income=1e9, net_income=1e9, gross_margin=30.0, operating_margin=10.0,
                opex_ratio=20.0, gm_change=1.0, opex_change=-1.0, revenue_3m_yoy=10.0)
    base.update(kw)
    return s.Metrics(**base)


def test_total_score():
    r = s.score(metrics(), BASE)
    assert (r.status, r.score_val, r.score_quality, r.score_trend, r.score) == (s.SCORED, 75.0, 25.0, 65.0, 60.0)
    assert r.score_raw == 60.0 and not r.capped


def test_quality_capped():
    assert s.score(metrics(roe_quality=35.0), BASE).score_quality == 100.0


def test_roe_years_partial_caps_quality():
    r = s.score(metrics(roe=25.0, roe_3y_avg=19.0, roe_quality=19.0, roe_years_used=2), BASE)
    assert r.score_quality == 50.0 and r.quality_capped
    r = s.score(metrics(roe=25.0, roe_3y_avg=None, roe_quality=20.0, roe_years_used=0), BASE)
    assert r.score_quality == 50.0
    r = s.score(metrics(roe=14.0, roe_3y_avg=8.0, roe_quality=8.0, roe_years_used=2), BASE)
    assert r.score_quality == 0.0 and not r.quality_capped


def test_trend_clamped_and_opex_direction():
    r = s.score(metrics(gm_change=-9.0, opex_change=-8.0, revenue_3m_yoy=-50.0), BASE)
    assert r.score_trend == round((0 + 100 + 0) / 3, 2)  # 營業費用率下降 8 個百分點得滿分


def test_cap_value_trap():
    # 估值 95、品質 80、趨勢 25 → 73.75 → 上限 68.81
    m = metrics(per_pct_10y=10.0, pbr_pct_10y=0.0, roe_quality=17.6, gm_change=-5.0, opex_change=5.0, revenue_3m_yoy=10.0)
    r = s.score(m, BASE)
    assert (r.score_val, r.score_quality, r.score_trend) == (95.0, 80.0, 25.0)
    assert (r.score_raw, r.cap, r.score, r.capped) == (73.75, 68.81, 68.81, True)


def test_cap_formula_points():
    assert (s.trend_cap(29.99), s.trend_cap(0.0), s.trend_cap(30.0)) == (82.47, 50.0, None)
    assert s.cap_at_floor() == 82.5 and s.cap_span() == 32.5


def test_cap_follows_params(monkeypatch):
    """上限常數每次由 PARAMS 計算：權重改變時，上限仍在 trend_floor 與不設上限的總分銜接。"""
    monkeypatch.setitem(s.PARAMS, "weights", {"估值": 0.4, "品質": 0.3, "趨勢": 0.3})
    assert s.cap_at_floor() == 79.0 and s.cap_span() == 29.0
    assert s.trend_cap(29.999) == 79.0


def test_cap_continuous_and_increasing():
    caps = [s.trend_cap(i / 100) for i in range(3000)]
    assert all(a <= b for a, b in zip(caps, caps[1:]))
    assert round(50 + 32.5 * (30 / 30) ** 3, 2) == 82.5


def test_cap_near_floor_not_binding():
    # 估值 95、品質 80、趨勢 29.99 → 75.00，上限 82.47 不生效
    m = metrics(per_pct_10y=10.0, pbr_pct_10y=0.0, roe_quality=17.6, gm_change=-2.001, opex_change=2.001, revenue_3m_yoy=-8.004)
    r = s.score(m, BASE)
    assert (r.score_trend, r.score_raw, r.cap, r.score, r.capped) == (29.99, 75.0, 82.47, 75.0, False)


def test_cap_trend_zero():
    m = metrics(per_pct_10y=0.0, pbr_pct_10y=0.0, roe_quality=20.0, gm_change=-9.0, opex_change=9.0, revenue_3m_yoy=-50.0)
    r = s.score(m, BASE)
    assert (r.score_raw, r.cap, r.score) == (75.0, 50.0, 50.0)


def test_cap_trend_at_floor_not_capped():
    r = s.score(metrics(gm_change=-5.0, opex_change=0.0, revenue_3m_yoy=-2.0), BASE)  # 0、50、45 → 31.67
    assert not r.capped and r.cap is None
    r = s.score(metrics(gm_change=-2.0, opex_change=2.0, revenue_3m_yoy=-8.0), BASE)  # 30、30、30 → 30.00
    assert r.score_trend == 30.0 and not r.capped and r.cap is None and r.score == r.score_raw


@pytest.mark.parametrize("start, short", [(date(2024, 6, 3), True), (date(2023, 12, 11), False), (date(2023, 12, 22), True)])
def test_history_start_date(start, short):
    base = date(2026, 12, 7)
    r = s.score(metrics(per_start=start), base)
    if short:
        assert (r.status, r.reason) == (s.UNSCORED, f"估值歷史不足 3 年（本益比資料起始日 {start}）")
    else:
        assert r.status == s.SCORED


def test_history_valid_days():
    r = s.score(metrics(per_valid_days=412), BASE)
    assert (r.status, r.reason) == (s.UNSCORED, "估值歷史不足 3 年（本益比有效交易日 412 日）")
    assert s.score(metrics(per_valid_days=600), BASE).status == s.SCORED


def test_history_only_pbr_short():
    r = s.score(metrics(pbr_start=date(2024, 6, 3)), date(2026, 12, 7))
    assert r.reason == "估值歷史不足 3 年（股價淨值比資料起始日 2024-06-03）"
    r = s.score(metrics(pbr_valid_days=599), BASE)
    assert r.reason == "估值歷史不足 3 年（股價淨值比有效交易日 599 日）"


def test_valuation_10y_pbr_zero_until_late_start():
    """本益比從 2016 年就有，股價淨值比 2024-06-03 前為 0：兩個指標的起始日、有效交易日數與百分位都排除 0。"""
    base = date(2026, 12, 7)
    days = [d.date() for d in pd.bdate_range(date(2016, 1, 4), base)]
    late = [d >= date(2024, 6, 3) for d in days]
    per = pd.DataFrame({"date": days, "PER": [12.0] * len(days),
                        "PBR": [(1.0 + i / 1e4) if ok else 0.0 for i, ok in enumerate(late)], "dividend_yield": 3.0})
    per_stat, pbr_stat = s.valuation_10y(per, base)
    assert per_stat.valid_start == date(2016, 12, 7)
    assert pbr_stat.valid_start == date(2024, 6, 3) and pbr_stat.days == sum(late) >= 600
    assert pbr_stat.percentile == 100.0  # 最新值是有效期間的最大值；為 0 的日子不算進分母
    m = metrics(per_start=per_stat.valid_start, pbr_start=pbr_stat.valid_start, pbr_valid_days=pbr_stat.days)
    assert s.score(m, base).reason == "估值歷史不足 3 年（股價淨值比資料起始日 2024-06-03）"
    # 個股報告的股價淨值比不排除 0，不受影響
    assert fundamentals.valuation(per, base)["PBR"]["10y"].days > pbr_stat.days


def test_operating_loss_ttm_before_roe():
    r = s.score(metrics(operating_income=-1.2e8, roe=5.0), BASE)
    assert (r.status, r.reason) == (s.EXCLUDED, s.OPERATING_LOSS_TTM)


def test_low_roe_excluded():
    r = s.score(metrics(roe=6.2), BASE)
    assert (r.status, r.reason) == (s.EXCLUDED, s.LOW_ROE)


def test_cash_quality_excluded():
    r = s.score(metrics(ocf_to_profit=0.4), BASE)
    assert (r.status, r.reason) == (s.EXCLUDED, s.LOW_CASH_QUALITY)


@pytest.mark.parametrize("ocf, oi, ni, ratio", [
    (4e6, 1e8, 8e6, 0.04),  # 稅後淨利偏低
    (2.43e8, 0.66e8, 155.67e8, 0.02),  # 獲利主要來自業外
    (3e8, 5e8, -1e8, 0.6),  # 稅後虧損不使指標缺值
])
def test_cash_ocf_to_profit(ocf, oi, ni, ratio):
    assert s.ocf_to_profit(ocf, oi, ni) == ratio


def test_cash_ocf_to_profit_nonpositive_denominator():
    assert s.ocf_to_profit(1e8, -1e8, -2e8) is None and s.ocf_to_profit(None, 1e8, 1e8) is None


def test_cash_low_net_income_excluded():
    r = s.score(metrics(ocf=4e6, operating_income=1e8, net_income=8e6, ocf_to_profit=0.04), BASE)
    assert (r.status, r.reason) == (s.EXCLUDED, s.LOW_CASH_QUALITY)


def test_net_loss_excluded_not_unscored():
    r = s.score(metrics(operating_income=5e8, net_income=-1e8, ocf=3e8, ocf_to_profit=0.6), BASE)
    assert (r.status, r.reason) == (s.EXCLUDED, s.NET_LOSS_TTM)


def test_net_loss_after_operating_loss():
    # 本業與稅後都虧損：分母 ≤ 0 使比率缺值，但結果仍為本業虧損，不列為未評分
    m = metrics(operating_income=-1.2e8, net_income=-2e8, ocf=1e8, ocf_to_profit=None)
    r = s.score(m, BASE)
    assert (r.status, r.reason) == (s.EXCLUDED, s.OPERATING_LOSS_TTM)


def test_net_loss_before_roe():
    r = s.score(metrics(net_income=-1e8, roe=-3.0), BASE)
    assert r.reason == s.NET_LOSS_TTM


def test_missing_metric_unscored_before_exclusion():
    m = metrics(roe=6.0, revenue_3m_yoy=None)
    m.missing["revenue_3m_yoy"] = "資料不足"
    r = s.score(m, BASE)
    assert r.status == s.UNSCORED and r.reason == "近 3 個月營收年增率缺值（資料不足）"


def test_missing_latin_label_has_space():
    m = metrics(roe=None)
    m.missing["roe"] = "資料不足"
    assert s.score(m, BASE).reason == "近 4 季 ROE 缺值（資料不足）"


def test_risk_metric_missing_does_not_unscore():
    assert s.score(metrics(fcf=None, debt_ratio=None, ni_to_oi=None, roe_change=None), BASE).status == s.SCORED


# ---- 3.1 風險標記 ----


def flags(**kw):
    return {f.name: f for f in s.risk_flags(metrics(**kw))}


def test_flag_non_operating_income():
    f = flags(ni_to_oi=1.5, fcf=1e8, debt_ratio=30.0, roe_change=0.0)
    assert (f["業外收益占比高"].status, f["業外收益占比高"].value) == (s.YES, "1.50 倍")
    assert s.flag_names(list(f.values())) == "業外收益占比高"


def test_flag_roe_drop():
    f = flags(roe_change=-6.5, fcf=1e8, debt_ratio=30.0, ni_to_oi=1.0)
    assert (f["ROE 下降"].status, f["ROE 下降"].value) == (s.YES, "-6.50 個百分點")
    assert flags(roe_change=-4.99)["ROE 下降"].status == s.NO


def test_flag_fcf_and_debt():
    f = flags(fcf=-3e8, debt_ratio=60.01, roe_change=0.0, ni_to_oi=1.0)
    assert (f["自由現金流為負"].status, f["自由現金流為負"].value) == (s.YES, "-3.00 億元")
    assert f["負債比偏高"].status == s.YES
    assert flags(debt_ratio=60.0)["負債比偏高"].status == s.NO


def test_flag_unknown():
    f = flags(fcf=None)["自由現金流為負"]
    assert f.status == s.UNKNOWN and "自由現金流缺值" in f.reason
    assert s.flag_names([f]) == "無"


def test_flags_do_not_change_score():
    assert s.score(metrics(ni_to_oi=3.0, fcf=-1e9, debt_ratio=90.0, roe_change=-20.0, roe_gap=50.0), BASE).score == 60.0


def test_flag_long_run_gap():
    f = flags(roe_gap=102.65)["獲利高於長期水準"]
    assert (f.status, f.value) == (s.YES, "+102.65 個百分點")
    assert flags(roe_gap=14.99)["獲利高於長期水準"].status == s.NO


def safe(**kw):
    """五個標記都為「否」的指標。"""
    base = dict(fcf=1e8, debt_ratio=30.0, roe_change=0.0, ni_to_oi=1.0, roe_gap=0.0)
    base.update(kw)
    return s.risk_flags(metrics(**base))


def test_risk_level_high_when_two_flags():
    assert s.risk_level(safe(debt_ratio=67.3, fcf=-1e8), 3.2e8) == ("高", "2 個標記成立：自由現金流為負、負債比偏高")


def test_risk_level_mid_one_flag():
    assert s.risk_level(safe(debt_ratio=67.3), 3.2e8) == ("中", "1 個標記成立：負債比偏高")


def test_risk_level_low_lots_but_enough_turnover():
    assert s.risk_level(safe(), 35_000_000)[0] == "低"  # 平均 245 張不影響


def test_risk_level_mid_low_turnover():
    assert s.risk_level(safe(), 14_500_000) == ("中", "近 20 日成交金額中位數 1,450 萬元，低於 2,000 萬元")


def test_risk_level_mid_unknown():
    level, reason = s.risk_level(safe(fcf=None), 3.2e8)
    assert level == "中" and reason == "自由現金流為負無法判斷"


def test_risk_level_rounds_turnover_before_comparing():
    assert s.risk_level(safe(), 19_996_000)[0] == "低"  # 顯示為 2,000 萬元，不得寫成「2,000 萬元，低於 2,000 萬元」
    assert s.risk_level(safe(), 19_994_000) == ("中", "近 20 日成交金額中位數 1,999 萬元，低於 2,000 萬元")


def test_risk_level_low():
    assert s.risk_level(safe(), 3.2e8) == ("低", "風險標記都不成立，成交金額足夠")


def cand(code, total):
    row = s.Stage1Row(code, "", "24", "", 1, 1, 1000, 1e8, 1, None)
    return s.Candidate(row, None, s.Scored(s.SCORED, score=total))


def test_rank_ties_by_code():
    ranked = s.rank([cand("2002", 70.25), cand("1301", 70.25), cand("2330", 80.0), s.Candidate(s.Stage1Row("9999", "", "24", "", 1, 1, 1, 1e8, 1, None))])
    assert [c.code for c in ranked] == ["2330", "1301", "2002"]
    assert [c.rank for c in ranked] == [1, 2, 3]


@pytest.mark.parametrize("n", [7, 12])
def test_rank_fewer_than_top(n):
    ranked = s.rank([cand(f"{i:04d}", float(i)) for i in range(n)])
    assert len(ranked) == n and ranked[0].rank == 1


# ---- 數值的四捨五入 ----


def test_rounding_half_to_even():
    """剛好落在 5 時取偶數，與 Python round() 相同：0.125 → 0.12。"""
    assert s.ocf_to_profit(0.125e8, 1e8, 1e8) == round(0.125, 2) == 0.12


def test_rounding_median_not_rounded():
    """中位數 12.345 不四捨五入，本益比 12.34 低於中位數。"""
    pers = [12.30, 12.34, 12.345, 12.40, 12.50]
    rows = [(str(i), p, 1.0 + i / 10, 100, 10**6) for i, p in enumerate(pers)]
    s1 = run_stage1([comp(c) for c, *_ in rows], rows)
    r = next(r for r in s1.rows if r.code == "1")
    assert r.per_median == 12.345 and r.per < r.per_median


def test_rounding_rel_val_from_unrounded_ratios():
    """相對估值與比值平均以未四捨五入的比值計算，再四捨五入到小數第 4 位。"""
    pers = [10.0, 30.0, 30.0, 30.0, 30.0]
    pbrs = [0.7, 2.1, 2.1, 2.1, 2.1]
    rows = [(str(i), p, b, 100, 10**6) for i, (p, b) in enumerate(zip(pers, pbrs))]
    r = next(r for r in run_stage1([comp(c) for c, *_ in rows], rows).rows if r.code == "0")
    assert r.rel_val == round(max(10 / 30, 0.7 / 2.1), 4) == 0.3333
    assert r.rel_val_avg == round((10 / 30 + 0.7 / 2.1) / 2, 4)


def test_rounding_roe_threshold_after_rounding():
    """近 4 季 ROE 7.996% 四捨五入後為 8.00%，以 8.00% 與門檻比較，不因 ROE 排除。"""
    roe = financial_statements.pct(7.996, 100)
    assert roe == 8.0
    assert s.score(metrics(roe=roe), BASE).status == s.SCORED


def test_rounding_quality_cap_after_rounding():
    """品質分數依公式為 50.004：先四捨五入為 50.00，再與上限 50 比較，不視為被壓低。"""
    r = s.score(metrics(roe=20.0, roe_quality=14.0005, roe_years_used=2), BASE)
    assert r.score_quality == 50.0 and not r.quality_capped


def test_turnover_median_scenario():
    """第 10、11 個值為 1,200 萬元與 1,300 萬元：中位數 1,250 萬元。"""
    r = run_turnover([{"1": 10_000_000}] * 9 + [{"1": 12_000_000}, {"1": 13_000_000}] + [{"1": 20_000_000}] * 9)
    assert r.turnover_median == 12_500_000 and s.turnover_wan(r.turnover_median) == 1250


def test_income_period_previous_year_used_as_latest():
    """年初尚未公布第一季：最新一期為上一年度第三季，仍以其累計營業利益判斷，不因年度不同而排除。"""
    val, _, turnover = frames([("1", 10, 1, 100, 10**6)])
    inc = pd.DataFrame([("1", 2026, 3, -5.0)], columns=["code", "year", "quarter", "operating_income"])
    r = s.stage1(s.Universe([comp("1")], {}), val, inc, turnover).rows[0]
    assert (r.income_period, r.excluded) == ((2026, 3), s.OPERATING_LOSS)


# ---- 使用者篩選條件（設定檔） ----

from stock_report.metrics.screen_config import ScreenConfig, parse  # noqa: E402


def run_user(rows, cfg: ScreenConfig, closes=None, yields=None, companies=None):
    """rows 同 frames()；closes 為 {代號: 收盤價}，yields 為 {代號: 殖利率}。"""
    val, inc, turnover = frames(rows)
    val["dividend_yield"] = [(yields or {}).get(c) for c in val["code"]]
    closes = {c: (p, BASE) for c, p in (closes or {}).items()}
    companies = companies or [comp(c) for c, *_ in rows]
    return s.stage1(s.Universe(companies, {}), val, inc, turnover, cfg, closes)


def reason(s1, code):
    return next(r for r in s1.rows if r.code == code).excluded


CHEAP = (8.0, 0.8, 100, 10**6)  # 本益比、股價淨值比、營業利益、每日成交股數


def test_user_filter_none_by_default():
    rows = [(str(i), 10 + i, 1 + i / 10, 100, 10**6) for i in range(6)]
    a = run_stage1([comp(c) for c, *_ in rows], rows)
    b = run_user(rows, ScreenConfig())
    assert [r.excluded for r in a.rows] == [r.excluded for r in b.rows]
    assert s.active_user_reasons(ScreenConfig()) == ()


def test_user_filter_per_equal_max_kept():
    """spec「本益比剛好等於上限」。"""
    rows = [("1", 15.0, 0.5, 100, 10**6), ("2", 15.01, 0.5, 100, 10**6)] + [(str(i), 30, 3, 100, 10**6) for i in range(3, 8)]
    s1 = run_user(rows, parse({"per": {"max": 15}}, None))
    assert reason(s1, "1") is None and reason(s1, "2") == s.PER_ABOVE_MAX


def test_user_filter_yield_blank_excluded():
    """spec「殖利率空白」「殖利率門檻」（2.99% 未達 3%）；剛好 3% 保留。"""
    rows = [(c, 8, 0.5, 100, 10**6) for c in "123"] + [(str(i), 30, 3, 100, 10**6) for i in range(4, 9)]
    s1 = run_user(rows, parse({"dividend_yield": {"min": 3}}, None), yields={"1": None, "2": 2.99, "3": 3.0})
    assert reason(s1, "1") == s.LOW_YIELD and reason(s1, "2") == s.LOW_YIELD and reason(s1, "3") is None


def test_user_filter_yield_not_set_zero_ok():
    """spec「未設定殖利率」：殖利率 0 不排除，也不列入使用者條件。"""
    rows = [("1", 8, 0.5, 100, 10**6)] + [(str(i), 30, 3, 100, 10**6) for i in range(2, 7)]
    s1 = run_user(rows, ScreenConfig(), yields={"1": 0.0})
    assert reason(s1, "1") is None and s.LOW_YIELD not in s.active_user_reasons(s1.config)


def test_user_filter_existing_reason_first():
    """spec「既有原因優先」：收盤價 600 元超過上限，但成交金額不足，只計入成交金額不足。"""
    s1 = run_user([("1", 8, 0.5, 100, 10)], parse({"price": {"max": 100}}, None), closes={"1": 600})
    assert reason(s1, "1") == s.LOW_TURNOVER


def test_user_filter_industry_only():
    """spec「只看特定產業」：鋼鐵工業的公司排除為產業別不在設定範圍。"""
    companies = [comp("1", "10"), comp("2", "24")]
    companies[0] = ListedCompany("1", "鋼", "鋼鐵工業", None, None, "10", 1000)
    s1 = run_user([("1", *CHEAP), ("2", *CHEAP)], parse({"industry": {"only": ["半導體業", "電子零組件業"]}}, None), companies=companies)
    assert reason(s1, "1") == s.INDUSTRY_FILTERED and reason(s1, "2") != s.INDUSTRY_FILTERED


def test_user_filter_industry_exclude():
    s1 = run_user([("1", *CHEAP)], parse({"industry": {"exclude": ["半導體業"]}}, None))
    assert reason(s1, "1") == s.INDUSTRY_FILTERED


def test_user_filter_price_range_and_no_price():
    rows = [(c, 8, 0.5, 100, 10**6) for c in "12345"] + [(str(i), 30, 3, 100, 10**6) for i in range(6, 11)]
    cfg = parse({"price": {"min": 10, "max": 100}}, None)
    s1 = run_user(rows, cfg, closes={"1": 9.99, "2": 10, "3": 100, "4": 100.5, **{str(i): 50 for i in range(6, 11)}})
    assert [reason(s1, c) for c in "12345"] == [s.PRICE_OUT_OF_RANGE, None, None, s.PRICE_OUT_OF_RANGE, s.NO_PRICE]


def test_user_filter_price_equal_bounds():
    """spec「上下限相同」：price.min = price.max = 100 時只保留收盤價剛好 100 元的公司。"""
    rows = [(c, 8, 0.5, 100, 10**6) for c in "123"] + [(str(i), 30, 3, 100, 10**6) for i in range(4, 9)]
    cfg = parse({"price": {"min": 100, "max": 100}}, None)
    s1 = run_user(rows, cfg, closes={"1": 99.99, "2": 100, "3": 100.01, **{str(i): 100 for i in range(4, 9)}})
    assert [reason(s1, c) for c in "123"] == [s.PRICE_OUT_OF_RANGE, None, s.PRICE_OUT_OF_RANGE]


def test_user_filter_no_price_only_when_price_set():
    s1 = run_user([("1", *CHEAP)], parse({"per": {"max": 20}}, None))
    assert reason(s1, "1") != s.NO_PRICE


def test_user_filter_order():
    """產業別 → 查無股價 → 股價範圍 → 本益比上限 → 殖利率，第一個不符合的即為原因。"""
    cfg = parse({"industry": {"exclude": ["半導體業"]}, "price": {"max": 5}, "per": {"max": 1}, "dividend_yield": {"min": 9}}, None)
    assert reason(run_user([("1", *CHEAP)], cfg, closes={"1": 50}), "1") == s.INDUSTRY_FILTERED
    cfg = parse({"price": {"max": 5}, "per": {"max": 1}, "dividend_yield": {"min": 9}}, None)
    assert reason(run_user([("1", *CHEAP)], cfg), "1") == s.NO_PRICE
    assert reason(run_user([("1", *CHEAP)], cfg, closes={"1": 50}), "1") == s.PRICE_OUT_OF_RANGE
    cfg = parse({"per": {"max": 1}, "dividend_yield": {"min": 9}}, None)
    assert reason(run_user([("1", *CHEAP)], cfg), "1") == s.PER_ABOVE_MAX
    assert s.active_user_reasons(parse({"price": {"min": 1}, "dividend_yield": {"min": 1}}, None)) == (s.NO_PRICE, s.PRICE_OUT_OF_RANGE, s.LOW_YIELD)


def test_user_filter_records_close_and_yield():
    s1 = run_user([("1", *CHEAP)], ScreenConfig(), closes={"1": 45.2}, yields={"1": 4.35})
    r = s1.rows[0]
    assert (r.close, r.close_date, r.dividend_yield) == (45.2, BASE, 4.35)


def test_median_unaffected_by_user_filters():
    """spec「使用者篩選條件不影響中位數」：設定前後每個產業別與全市場中位數相同。"""
    companies = [comp(str(i), "24" if i < 8 else "10") for i in range(14)]
    rows = [(str(i), 5 + i * 1.5, 0.4 + i / 10, 100, 10**6) for i in range(14)]
    closes = {str(i): 20 + i * 15 for i in range(14)}
    base = run_user(rows, ScreenConfig(), closes=closes, companies=companies)
    cfg = parse({"price": {"max": 100}, "industry": {"only": ["半導體業"]}}, None)
    filtered = run_user(rows, cfg, closes=closes, companies=companies)
    assert any(r.excluded in s.USER_REASONS for r in filtered.rows)
    assert base.medians == filtered.medians and base.market == filtered.market


def test_rank_top_20():
    """spec「前 20 名」：31 家評分，前 20 名之外 11 家。"""
    ranked = s.rank([cand(f"{i:04d}", float(i)) for i in range(31)])
    top = parse({"report": {"top": 20}}, None).top
    assert len(ranked[:top]) == 20 and len(ranked[top:]) == 11 and ranked[19].rank == 20


def test_param_labels_no_top():
    assert "前幾名" not in dict(s.param_labels())
