from datetime import date

import pandas as pd
import pytest

from finmind_helpers import fixture_for
from stock_report.data.finmind import BALANCE, CASH_FLOW, INCOME, NORMALIZERS
from stock_report.metrics import financial_statements as fs
from stock_report.metrics.financial_statements import NOT_APPLICABLE

Q = fs.quarter_end
YI = 1e8


def load(dataset: str, code: str) -> pd.DataFrame:
    return NORMALIZERS[dataset](fixture_for(dataset, code)["data"])


@pytest.fixture(scope="module")
def q2408() -> pd.DataFrame:
    return fs.quarterly(load(INCOME, "2408"), load(BALANCE, "2408"), load(CASH_FLOW, "2408"))


@pytest.fixture(scope="module")
def q2881() -> pd.DataFrame:
    return fs.quarterly(load(INCOME, "2881"), load(BALANCE, "2881"), load(CASH_FLOW, "2881"))


def make_q(rows: dict[date, dict]) -> pd.DataFrame:
    """手寫的小型資料：rows = {季末: {欄名: 值}}，欄名用寬表的原始英文欄名。"""
    inc_cols = ["Revenue", "GrossProfit", "OperatingIncome", "EquityAttributableToOwnersOfParent", "EPS", "NetIncome"]
    bal_cols = ["TotalAssets", "Liabilities", "CurrentAssets", "CurrentLiabilities", "CashAndCashEquivalents",
                "Inventories", "AccountsReceivableNet", "ParentEquity"]
    cf_cols = ["CashFlowsFromOperatingActivities", "PropertyAndPlantAndEquipment", "CashBalancesEndOfPeriod"]

    def frame(cols, rename=None):
        data = [{"date": d, **{c: r.get(c, float("nan")) for c in cols}} for d, r in rows.items()]
        df = pd.DataFrame(data, columns=["date", *cols])
        return df.rename(columns=rename or {})

    bal = frame(bal_cols, {"ParentEquity": "EquityAttributableToOwnersOfParent"})
    return fs.quarterly(frame(inc_cols), bal, frame(cf_cols))


# ---- 3.1 單季化 ----


def test_single_quarter_third_quarter():
    q = make_q({Q(2026, 2): {"CashFlowsFromOperatingActivities": 874.08 * YI},
                Q(2026, 3): {"CashFlowsFromOperatingActivities": 1848.33 * YI}})
    assert round(q.at[Q(2026, 3), "OCF"] / YI, 2) == 974.25


def test_single_quarter_missing_previous():
    q = make_q({Q(2026, 1): {"CashFlowsFromOperatingActivities": 100.0},
                Q(2026, 3): {"CashFlowsFromOperatingActivities": 300.0}})
    assert q.at[Q(2026, 1), "OCF"] == 100.0
    assert pd.isna(q.at[Q(2026, 3), "OCF"])


def test_single_quarter_2408_fixture(q2408):
    assert round(q2408.at[Q(2026, 2), "OCF_cum"] / YI, 2) == 874.08
    assert round(q2408.at[Q(2026, 3), "OCF"] / YI, 2) == 974.25
    # 單季加總回到全年累計
    year = [Q(2025, k) for k in (1, 2, 3, 4)]
    assert sum(q2408.at[d, "OCF"] for d in year) == pytest.approx(q2408.at[Q(2025, 4), "OCF_cum"])


# ---- 3.2 期末現金核對 ----


def test_cash_check_consistent(q2408):
    assert round(q2408.at[Q(2026, 3), "Cash"] / YI, 2) == 2899.28
    assert fs.cash_check(q2408) == []


def test_cash_check_only_recent_8_quarters():
    rows = {fs.prev_quarter_end(Q(2026, 3), i): {"Revenue": 1.0, "CashBalancesEndOfPeriod": 10.0, "CashAndCashEquivalents": 10.0}
            for i in range(12)}
    rows[Q(2023, 2)] = {"Revenue": 1.0, "CashBalancesEndOfPeriod": 1e9, "CashAndCashEquivalents": 10.0}  # 8 季之外
    assert fs.cash_check(make_q(rows)) == []
    rows[Q(2025, 1)] = {"Revenue": 1.0, "CashBalancesEndOfPeriod": 1e9, "CashAndCashEquivalents": 10.0}
    assert [m.date for m in fs.cash_check(make_q(rows))] == [Q(2025, 1)]


def test_cash_check_financial_not_applicable(q2881):
    assert fs.cash_check(q2881, is_financial=True) is NOT_APPLICABLE


def test_cash_check_mismatch():
    q = make_q({Q(2026, 3): {"Revenue": 1.0, "CashBalancesEndOfPeriod": 100.00 * YI, "CashAndCashEquivalents": 98.50 * YI},
                Q(2026, 2): {"Revenue": 1.0, "CashBalancesEndOfPeriod": 5000.0, "CashAndCashEquivalents": 4500.0}})
    out = fs.cash_check(q)
    assert [m.date for m in out] == [Q(2026, 3)]  # 2026 Q2 的 500 元差額不揭露  # 500 元差額視為四捨五入誤差
    assert round(out[0].difference / YI, 2) == 1.50


# ---- 3.3 近 4 季、年度、獲利能力 ----


def test_ttm_quarters(q2408):
    t = fs.ttm(q2408)
    assert t.end_date == Q(2026, 3)
    assert t.quarters == [Q(2025, 4), Q(2026, 1), Q(2026, 2), Q(2026, 3)]


def test_ttm_missing_quarter_is_none():
    rows = {Q(2025, 4): {"Revenue": 100.0, "GrossProfit": 50.0}, Q(2026, 2): {"Revenue": 100.0, "GrossProfit": 50.0},
            Q(2026, 3): {"Revenue": 100.0, "GrossProfit": 50.0}}  # 缺 2026 Q1
    t = fs.ttm(make_q(rows))
    assert t.profitability.gross_margin is None and t.profitability.net_margin is None


def test_quarter_gross_margin_2408(q2408):
    row = fs.quarter_table(q2408)[0]
    assert row.date == Q(2026, 3)
    assert row.margins.gross_margin == 85.67


def test_margin_nonpositive_revenue():
    assert fs.pct(10, 0) is None and fs.pct(10, -5) is None and fs.pct(None, 5) is None


def test_annual_excludes_current_year(q2408):
    a = fs.annual(q2408)
    assert a.rows[0].year == 2025
    assert len(a.rows) == 10 and a.first_year == 2016


# ---- 3.4 ROE、ROA ----


def test_ttm_roe():
    rows = {Q(2025, 3): {"ParentEquity": 900.0, "TotalAssets": 1000.0}}
    for d in (Q(2025, 4), Q(2026, 1), Q(2026, 2)):
        rows[d] = {"Revenue": 1.0, "EquityAttributableToOwnersOfParent": 50.0, "NetIncome": 50.0}
    rows[Q(2026, 3)] = {"Revenue": 1.0, "EquityAttributableToOwnersOfParent": 50.0, "NetIncome": 50.0,
                        "ParentEquity": 1100.0, "TotalAssets": 3000.0}
    p = fs.ttm(make_q(rows)).profitability
    assert p.roe == 20.00
    assert p.roa == 10.00  # 200 ÷ ((3000 + 1000) ÷ 2)


def test_annual_roe_missing_prior_year_end():
    rows = {Q(2016, k): {"Revenue": 1.0, "EquityAttributableToOwnersOfParent": 1.0, "NetIncome": 1.0,
                         "ParentEquity": 10.0, "TotalAssets": 10.0} for k in (1, 2, 3, 4)}
    a = fs.annual(make_q(rows))
    assert a.rows[0].year == 2016 and a.rows[0].profitability.roe is None


# ---- 3.5 財務結構、現金流、存貨與應收 ----


def test_structure_debt_ratio(q2408):
    s = fs.structure(q2408, Q(2026, 3))
    assert s.debt_ratio == 19.41
    assert s.current_ratio == fs.pct(q2408.at[Q(2026, 3), "CurrentAssets"], q2408.at[Q(2026, 3), "CurrentLiabilities"])


def test_cash_flow_free_cash_flow():
    q = make_q({Q(2026, 1): {"CashFlowsFromOperatingActivities": 974.25 * YI, "PropertyAndPlantAndEquipment": -120.00 * YI}})
    assert round(q.at[Q(2026, 1), "Capex"] / YI, 2) == 120.00
    assert round(q.at[Q(2026, 1), "FCF"] / YI, 2) == 854.25


def test_cash_flow_negative_net_income():
    rows = {Q(2025, 4): {"Revenue": 1.0, "NetIncome": -20 * YI, "CashFlowsFromOperatingActivities": 10.0}}
    for k in (1, 2, 3):
        rows[Q(2026, k)] = {"Revenue": 1.0, "NetIncome": -10 * YI, "CashFlowsFromOperatingActivities": 10.0 * k}
    t = fs.ttm(make_q(rows))
    assert t.ocf_to_net_income is None
    assert t.ocf_to_net_income_note == "稅後淨利非正值，不適用"


def test_cash_flow_ratio_2408(q2408):
    t = fs.ttm(q2408)
    assert t.ocf_to_net_income == round(t.ocf / sum(q2408.at[d, "NetIncome"] for d in t.quarters), 2)


def test_working_capital_inventory_yoy():
    rows = {Q(2025, 3): {"Revenue": 1.0, "Inventories": 250.00 * YI}, Q(2026, 2): {"Revenue": 1.0, "Inventories": 190 * YI},
            Q(2026, 3): {"Revenue": 1.0, "Inventories": 208.53 * YI}}
    inv = fs.working_capital(make_q(rows))[0]
    assert inv.label == "存貨"
    assert inv.yoy == -16.59
    assert inv.qoq == 9.75  # (208.53 − 190) ÷ 190


# ---- 3.6 金融保險業 ----


def test_financial_not_applicable(q2881):
    t = fs.ttm(q2881, is_financial=True)
    assert t.profitability.gross_margin is NOT_APPLICABLE
    assert t.profitability.operating_margin is NOT_APPLICABLE
    assert t.ocf is NOT_APPLICABLE and t.capex is NOT_APPLICABLE and t.fcf is NOT_APPLICABLE
    assert t.ocf_to_net_income is NOT_APPLICABLE
    assert isinstance(t.profitability.roe, float) and isinstance(t.profitability.roa, float)
    row = fs.quarter_table(q2881, is_financial=True)[0]
    assert row.structure.current_ratio is NOT_APPLICABLE
    assert isinstance(row.structure.debt_ratio, float)
    assert row.missing_items == []  # 不適用的科目不算「財報無此科目」
    assert all(i.latest is NOT_APPLICABLE for i in fs.working_capital(q2881, is_financial=True))


def test_non_financial_missing_item_is_none():
    q = make_q({Q(2026, 3): {"Revenue": 100.0, "NetIncome": 10.0}})
    row = fs.quarter_table(q)[0]
    assert row.margins.gross_margin is None
    assert "營業毛利" in row.missing_items


# ---- 3.7 呈現期間 ----


def test_presentation_eight_quarters(q2408):
    rows = fs.quarter_table(q2408)
    assert [r.date for r in rows] == [fs.prev_quarter_end(Q(2026, 3), i) for i in range(8)]


def test_presentation_data_from_2019():
    rows = {Q(y, k): {"Revenue": 1.0} for y in range(2019, 2027) for k in (1, 2, 3, 4) if (y, k) <= (2026, 3)}
    a = fs.annual(make_q(rows))
    assert a.first_year == 2019 and a.rows[0].year == 2025 and len(a.rows) == 7


def test_missing_statement_passed_as_none(q2408):
    q = fs.quarterly(load(INCOME, "2408"), load(BALANCE, "2408"), None)
    assert q["OCF"].isna().all()
    assert fs.quarter_table(q)[0].margins.gross_margin == 85.67


def test_income_missing_keeps_balance_and_cash_flow():
    q = fs.quarterly(None, load(BALANCE, "2408"), load(CASH_FLOW, "2408"))
    assert fs.latest_quarter(q) == Q(2026, 3)
    row = fs.quarter_table(q)[0]
    assert row.structure.debt_ratio == 19.41
    assert round(row.ocf / YI, 2) == 974.25
    assert row.margins.gross_margin is None
    assert row.missing_items == []  # 整張損益表無法取得，不算「財報無此科目」
    inv = fs.working_capital(q)[0]
    assert inv.latest is not None
    t = fs.ttm(q)
    assert t.profitability.gross_margin is None and t.ocf is not None
