import pytest

from stock_report.dates import shift_month


@pytest.mark.parametrize(
    "args,expected",
    [((2026, 12, -13), (2025, 11)), ((2026, 1, -1), (2025, 12)), ((2025, 12, 1), (2026, 1)), ((2026, 5, 0), (2026, 5))],
)
def test_shift_month(args, expected):
    assert shift_month(*args) == expected
