from datetime import date

import pytest

from stock_report.dates import shift_month, years_before


@pytest.mark.parametrize(
    "args,expected",
    [((2026, 12, -13), (2025, 11)), ((2026, 1, -1), (2025, 12)), ((2025, 12, 1), (2026, 1)), ((2026, 5, 0), (2026, 5))],
)
def test_shift_month(args, expected):
    assert shift_month(*args) == expected


@pytest.mark.parametrize(
    "d,years,expected",
    [(date(2026, 12, 4), 10, date(2016, 12, 4)), (date(2028, 2, 29), 3, date(2025, 2, 28)), (date(2028, 2, 29), 4, date(2024, 2, 29))],
)
def test_years_before(d, years, expected):
    assert years_before(d, years) == expected
