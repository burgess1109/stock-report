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
    """rows：[(代號, 本益比, 股價淨值比, 營業利益, 每日成交股數)]；營業利益為 "absent" 時不列入損益表。"""
    val = pd.DataFrame([(c, per, pbr) for c, per, pbr, _, _ in rows], columns=["code", "per", "pbr"])
    inc = pd.DataFrame(
        [(c, 2026, 3, op) for c, _, _, op, _ in rows if op != "absent"], columns=["code", "year", "quarter", "operating_income"]
    )
    vols = {d: {c: v for c, _, _, _, v in rows} for d in D}
    return val, inc, vols


def run_stage1(companies, rows):
    val, inc, vols = frames(rows)
    return s.stage1(s.Universe(companies, {}), val, inc, vols)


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


def test_low_volume_150_lots():
    val, inc, _ = frames([("1", 10, 1, 100, 0)])
    vols = {date(2026, 11, i): {"1": 150_000} for i in range(1, 21)}  # 20 日合計 3,000,000 股
    r = s.stage1(s.Universe([comp("1")], {}), val, inc, vols).rows[0]
    assert r.volume_avg == 150 and r.excluded == s.LOW_VOLUME


def test_suspended_days_count_as_zero():
    val, inc, _ = frames([("1", 10, 1, 100, 0)])
    vols = {date(2026, 11, i): ({} if i <= 2 else {"1": 250_000}) for i in range(1, 21)}  # 2 日不在表中
    r = s.stage1(s.Universe([comp("1")], {}), val, inc, vols).rows[0]
    assert r.volume_avg == 250_000 * 18 / 1000 / 20  # 仍除以 20


def test_only_first_reason_recorded():
    s1 = run_stage1([comp("1")], [("1", None, 1, 100, 0)])  # 本益比空白且成交量不足
    assert s1.rows[0].excluded == s.NO_PER
    assert s1.count(s.NO_PER) == 1 and s1.count(s.LOW_VOLUME) == 0


def test_nonpositive_per_is_no_per():
    s1 = run_stage1([comp("1")], [("1", 0, 1, 100, 10**6)])
    assert s1.rows[0].excluded == s.NO_PER


def test_zero_pbr_is_no_pbr_and_not_in_median():
    rows = [("1", 8.5, 0.0, 100, 10**6), ("2", 10, 1.0, 100, 10**6), ("3", 12, 1.2, 100, 10**6),
            ("4", 14, 1.4, 100, 10**6), ("5", 16, 1.6, 100, 10**6), ("6", 18, 1.8, 100, 10**6)]
    s1 = run_stage1([comp(c) for c, *_ in rows], rows)
    assert s1.rows[0].excluded == s.NO_PBR and s1.rows[0].rel_val is None
    assert s1.medians["24"].size == 5 and s1.medians["24"].pbr == 1.4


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
    assert s1.medians["24"].per == 13 and not s1.medians["24"].fallback


def test_median_population_includes_low_volume_but_not_no_per():
    rows = [("1", 8, 1, 100, 0), ("2", 10, 1, 100, 10**6), ("3", 12, 1, 100, 10**6), ("4", 14, 1, -1, 10**6),
            ("5", 20, 1, 100, 10**6), ("6", None, 1, 100, 10**6)]
    s1 = run_stage1([comp(c) for c, *_ in rows], rows)
    assert s1.medians["24"].size == 5 and s1.medians["24"].per == 12


def test_small_industry_falls_back_to_market():
    big = [(str(i), 10 + i, 1 + i / 10, 100, 10**6) for i in range(6)]
    small = [("g1", 5, 0.5, 100, 10**6), ("g2", 30, 3, 100, 10**6), ("g3", 40, 4, 100, 10**6), ("g4", 50, 5, 100, 10**6)]
    companies = [comp(c) for c, *_ in big] + [comp(c, "08") for c, *_ in small]
    s1 = run_stage1(companies, big + small)
    m = s1.medians["08"]
    assert m.fallback and m.size == 4 and m.per == s1.market.per
    assert s1.fallback_industries == [("產業08", 4)]


def test_rel_val():
    # 產業中位數本益比 20、股價淨值比 1.5：5 家，取中間值
    rows = [("1", 10, 0.9, 100, 10**6), ("2", 15, 1.2, 100, 10**6), ("3", 20, 1.5, 100, 10**6),
            ("4", 25, 2.0, 100, 10**6), ("5", 30, 2.5, 100, 10**6)]
    s1 = run_stage1([comp(c) for c, *_ in rows], rows)
    r = s1.rows[0]
    assert (r.per_median, r.pbr_median) == (20, 1.5)
    assert r.rel_val == 0.55


def test_only_one_below_median_not_cheap():
    rows = [("1", 10, 1.8, 100, 10**6), ("2", 15, 1.2, 100, 10**6), ("3", 20, 1.5, 100, 10**6),
            ("4", 25, 2.0, 100, 10**6), ("5", 30, 2.5, 100, 10**6)]
    s1 = run_stage1([comp(c) for c, *_ in rows], rows)
    assert s1.rows[0].excluded == s.NOT_CHEAP and s1.rows[0].rel_val is None


# ---- 3.4 第二段候選 ----


def test_shortlist_cap_and_order():
    rows = [s.Stage1Row(f"{i:04d}", "", "24", "", 1, 1, 1000, 1, None, rel_val=round(0.5 + (i % 7) / 100, 4)) for i in range(57)]
    s1 = s.Stage1(rows, {}, s.Median(None, None, 0, False), 20)
    picked, over = s.shortlist(s1)
    assert len(picked) == 40 and over == 17
    keys = [(r.rel_val, r.code) for r in picked]
    assert keys == sorted(keys)  # 相對估值相同時依代號


# ---- 1.x 第二段指標 ----


def load(dataset, code):
    return NORMALIZERS[dataset](fixture_for(dataset, code)["data"])


def test_metrics_match_stock_report_formulas():
    per, inc, bal, cf, rev = load(PER, "2408"), load(INCOME, "2408"), load(BALANCE, "2408"), load(CASH_FLOW, "2408"), load(REVENUE, "2330")
    m = s.stage2_metrics(per, inc, bal, cf, rev, BASE)
    q = financial_statements.quarterly(inc, bal, cf)
    t = financial_statements.ttm(q)
    assert (m.roe, m.gross_margin, m.operating_margin, m.ocf_to_ni) == (
        t.profitability.roe, t.profitability.gross_margin, t.profitability.operating_margin, t.ocf_to_net_income
    )
    assert m.fcf == t.fcf and m.debt_ratio == financial_statements.structure(q, t.end_date).debt_ratio
    assert m.operating_income == financial_statements.quarters_total(q, "OperatingIncome", t.quarters)
    v = fundamentals.valuation(per, BASE)
    assert m.per_pct_10y == v["PER"]["10y"].percentile and m.pbr_pct_10y == v["PBR"]["10y"].percentile
    assert m.per_start == date(2016, 12, 5)
    assert m.quarter_end == date(2026, 9, 30) and m.gm_change is not None and m.opex_change is not None
    prior = financial_statements.ttm(q[q.index <= date(2025, 9, 30)])
    assert m.roe_change == round(t.profitability.roe - prior.profitability.roe, 2)
    roes = {r.year: r.profitability.roe for r in financial_statements.annual(q).rows}
    assert m.roe_3y_avg == round((roes[2023] + roes[2024] + roes[2025]) / 3, 2)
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


def test_roe_years_insufficient_uses_ttm_only():
    qs = {qe(y, q): (100, 30, 10) for y in (2024, 2025) for q in (1, 2, 3, 4)}
    qs.update({qe(2026, q): (100, 30, 10) for q in (1, 2, 3)})
    m = metrics_for(qs)
    assert m.roe_3y_avg is None and m.roe_quality == m.roe and m.roe_gap is None
    assert m.roe_years_note == "近 3 個完整年度 ROE 不足，品質分數只用近 4 季"
    assert {f.name: f for f in s.risk_flags(m)}["獲利高於長期水準"].status == s.UNKNOWN


def test_roe_years_gap_not_backfilled():
    # 2024 缺第二季：不改用 2022 遞補，品質用 ROE 只用近 4 季
    qs = {qe(y, q): (100, 30, 10) for y in (2022, 2023, 2024, 2025) for q in (1, 2, 3, 4) if (y, q) != (2024, 2)}
    qs.update({qe(2026, q): (100, 30, 10) for q in (1, 2, 3)})
    m = metrics_for(qs)
    assert m.roe_3y_avg is None and m.roe_quality == m.roe
    assert m.roe_years_note == "近 3 個完整年度 ROE 不足，品質分數只用近 4 季"


def test_ni_to_oi():
    # 近 4 季稅後淨利 30、營業利益 20 → 1.50
    qs = eight_quarters((100, 30, 5), (100, 30, 5))
    m = metrics_for(qs, {d: 7.5 for d in list(qs)[4:]})
    assert m.ni_to_oi == 1.5


# ---- 2.x 判斷順序與分數 ----


def metrics(**kw):
    base = dict(per_pct_10y=20.0, pbr_pct_10y=30.0, per_start=date(2016, 12, 5), roe=14.0, roe_3y_avg=11.0, roe_quality=11.0,
                ocf_to_ni=1.2, operating_income=1e9, gross_margin=30.0, operating_margin=10.0, opex_ratio=20.0,
                gm_change=1.0, opex_change=-1.0, revenue_3m_yoy=10.0)
    base.update(kw)
    return s.Metrics(**base)


def test_total_score():
    r = s.score(metrics(), BASE)
    assert (r.status, r.score_val, r.score_quality, r.score_trend, r.score) == (s.SCORED, 75.0, 25.0, 65.0, 60.0)
    assert r.score_raw == 60.0 and not r.capped


def test_quality_capped():
    assert s.score(metrics(roe_quality=35.0), BASE).score_quality == 100.0


def test_trend_clamped_and_opex_direction():
    r = s.score(metrics(gm_change=-9.0, opex_change=-8.0, revenue_3m_yoy=-50.0), BASE)
    assert r.score_trend == round((0 + 100 + 0) / 3, 2)  # 營業費用率下降 8 個百分點得滿分


def test_value_trap_cap():
    # 估值 95、品質 80、趨勢 25 → 73.75 → 上限 50
    m = metrics(per_pct_10y=10.0, pbr_pct_10y=0.0, roe_quality=17.6, gm_change=-5.0, opex_change=5.0, revenue_3m_yoy=10.0)
    r = s.score(m, BASE)
    assert (r.score_val, r.score_quality, r.score_trend) == (95.0, 80.0, 25.0)
    assert (r.score_raw, r.score, r.capped) == (73.75, 50.0, True)


def test_trend_at_floor_not_capped():
    r = s.score(metrics(gm_change=-5.0, opex_change=0.0, revenue_3m_yoy=-2.0), BASE)  # 0、50、45 → 31.67
    assert not r.capped
    r = s.score(metrics(gm_change=-2.0, opex_change=2.0, revenue_3m_yoy=-8.0), BASE)  # 30、30、30 → 30.00
    assert r.score_trend == 30.0 and not r.capped and r.score == r.score_raw


@pytest.mark.parametrize("start, short", [(date(2024, 6, 3), True), (date(2023, 12, 11), False), (date(2023, 12, 22), True)])
def test_valuation_history(start, short):
    base = date(2026, 12, 7)
    r = s.score(metrics(per_start=start), base)
    if short:
        assert (r.status, r.reason) == (s.UNSCORED, f"估值歷史不足 3 年（資料起始日 {start}）")
    else:
        assert r.status == s.SCORED


def test_operating_loss_ttm_before_roe():
    r = s.score(metrics(operating_income=-1.2e8, roe=5.0), BASE)
    assert (r.status, r.reason) == (s.EXCLUDED, s.OPERATING_LOSS_TTM)


def test_low_roe_excluded():
    r = s.score(metrics(roe=6.2), BASE)
    assert (r.status, r.reason) == (s.EXCLUDED, s.LOW_ROE)


def test_low_cash_quality_excluded():
    r = s.score(metrics(ocf_to_ni=0.4), BASE)
    assert (r.status, r.reason) == (s.EXCLUDED, s.LOW_CASH_QUALITY)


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


def test_risk_level_high_when_flag():
    assert s.risk_level(safe(debt_ratio=67.3), 961) == ("高", "負債比偏高")


def test_risk_level_mid_low_volume():
    assert s.risk_level(safe(), 245) == ("中", "近 20 日平均成交量 245 張，低於 500 張")


def test_risk_level_mid_unknown():
    level, reason = s.risk_level(safe(fcf=None), 3933)
    assert level == "中" and reason == "自由現金流為負無法判斷"


def test_risk_level_rounds_volume_before_comparing():
    assert s.risk_level(safe(), 499.6)[0] == "低"  # 顯示為 500 張，不得寫成「500 張，低於 500 張」
    assert s.risk_level(safe(), 499.4) == ("中", "近 20 日平均成交量 499 張，低於 500 張")


def test_risk_level_low():
    assert s.risk_level(safe(), 3933)[0] == "低"


def cand(code, total):
    row = s.Stage1Row(code, "", "24", "", 1, 1, 1000, 1, None)
    return s.Candidate(row, None, s.Scored(s.SCORED, score=total))


def test_rank_ties_by_code():
    ranked = s.rank([cand("2002", 70.25), cand("1301", 70.25), cand("2330", 80.0), s.Candidate(s.Stage1Row("9999", "", "24", "", 1, 1, 1, 1, None))])
    assert [c.code for c in ranked] == ["2330", "1301", "2002"]
    assert [c.rank for c in ranked] == [1, 2, 3]


@pytest.mark.parametrize("n", [7, 12])
def test_rank_fewer_than_top(n):
    ranked = s.rank([cand(f"{i:04d}", float(i)) for i in range(n)])
    assert len(ranked) == n and ranked[0].rank == 1
