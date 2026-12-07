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


# ---- 4.1 第二段指標 ----


def load(dataset, code):
    return NORMALIZERS[dataset](fixture_for(dataset, code)["data"])


def test_metrics_match_stock_report_formulas():
    per, inc, bal, cf, rev = load(PER, "2330"), load(INCOME, "2408"), load(BALANCE, "2408"), load(CASH_FLOW, "2408"), load(REVENUE, "2330")
    m = s.stage2_metrics(per, inc, bal, cf, rev, BASE)
    t = financial_statements.ttm(financial_statements.quarterly(inc, bal, cf))
    assert (m.roe, m.gross_margin, m.operating_margin, m.ocf_to_ni) == (
        t.profitability.roe, t.profitability.gross_margin, t.profitability.operating_margin, t.ocf_to_net_income
    )
    v = fundamentals.valuation(per, BASE)
    assert m.per_pct_10y == v["PER"]["10y"].percentile and m.pbr_pct_10y == v["PBR"]["10y"].percentile
    cum = fundamentals.cumulative_revenue(fundamentals.revenue_table(rev))
    assert m.revenue_ytd_yoy == cum.ytd_yoy
    assert m.quarter_end == date(2026, 9, 30) and m.gm_change is not None


def statements(quarters: dict[date, tuple[float, float, float]]):
    """quarters：{季末: (營收, 毛利, 營業利益)}；權益與現金流固定，讓近 4 季比率可算。"""
    inc = pd.DataFrame([
        {"date": d, "Revenue": r, "GrossProfit": g, "OperatingIncome": o, "NetIncome": o, "EquityAttributableToOwnersOfParent": o, "EPS": 1}
        for d, (r, g, o) in quarters.items()
    ])
    bal = pd.DataFrame([{"date": d, "TotalAssets": 1000, "EquityAttributableToOwnersOfParent": 500} for d in quarters])
    cf = pd.DataFrame([{"date": d, "CashFlowsFromOperatingActivities": 10 * (financial_statements.quarter_of(d)),
                        "PropertyAndPlantAndEquipment": 0, "CashBalancesEndOfPeriod": 0} for d in quarters])
    return inc, bal, cf


def qe(y, q):
    return financial_statements.quarter_end(y, q)


def test_gross_margin_change():
    # 2025 Q4～2026 Q3 毛利率 32.50%；2024 Q4～2025 Q3 毛利率 35.00%
    qs = {}
    for y, q in [(2024, 4), (2025, 1), (2025, 2), (2025, 3)]:
        qs[qe(y, q)] = (100, 35, 10)
    for y, q in [(2025, 4), (2026, 1), (2026, 2), (2026, 3)]:
        qs[qe(y, q)] = (100, 32.5, 10)
    inc, bal, cf = statements(qs)
    m = s.stage2_metrics(load(PER, "2330"), inc, bal, cf, load(REVENUE, "2330"), BASE)
    assert m.gross_margin == 32.5 and m.gm_change == -2.5 and m.om_change == 0


def test_six_quarters_change_missing():
    qs = {qe(y, q): (100, 30, 10) for y, q in [(2025, 2), (2025, 3), (2025, 4), (2026, 1), (2026, 2), (2026, 3)]}
    inc, bal, cf = statements(qs)
    m = s.stage2_metrics(load(PER, "2330"), inc, bal, cf, load(REVENUE, "2330"), BASE)
    assert m.gm_change is None and m.missing["gm_change"] == "財報不足 8 季"
    assert s.score(m).reason == "毛利率變化缺值（財報不足 8 季）" and s.score(m).status == s.UNSCORED


# ---- 4.2 分數與排序 ----


def metrics(**kw):
    base = dict(per_pct_10y=20.0, pbr_pct_10y=30.0, roe=14.0, ocf_to_ni=1.2, gross_margin=30.0, operating_margin=10.0,
                gm_change=1.0, om_change=-2.0, revenue_ytd_yoy=10.0)
    base.update(kw)
    return s.Metrics(**base)


def test_total_score():
    r = s.score(metrics())
    assert (r.status, r.score_val, r.score_quality, r.score_trend, r.score) == (s.SCORED, 75.0, 50.0, 55.0, 63.75)


def test_quality_capped():
    assert s.score(metrics(roe=35.0)).score_quality == 100.0


def test_trend_clamped():
    r = s.score(metrics(gm_change=-9.0, om_change=8.0, revenue_ytd_yoy=-50.0))
    assert r.score_trend == round((0 + 100 + 0) / 3, 2)


def test_low_roe_excluded():
    r = s.score(metrics(roe=6.2))
    assert (r.status, r.reason) == (s.EXCLUDED, s.LOW_ROE)


def test_low_cash_quality_excluded():
    r = s.score(metrics(ocf_to_ni=0.4))
    assert (r.status, r.reason) == (s.EXCLUDED, s.LOW_CASH_QUALITY)


def test_missing_metric_unscored_before_exclusion():
    m = metrics(roe=6.0, revenue_ytd_yoy=None)
    m.missing["revenue_ytd_yoy"] = "資料不足"
    r = s.score(m)
    assert r.status == s.UNSCORED and r.reason == "今年累計營收年增率缺值（資料不足）"


def test_missing_latin_label_has_space():
    m = metrics(roe=None)
    m.missing["roe"] = "資料不足"
    assert s.score(m).reason == "近 4 季 ROE 缺值（資料不足）"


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
