import math

import pandas as pd
import pytest

from stock_report.numbers import to_float


@pytest.mark.parametrize("v", [None, float("nan"), pd.NA, "abc", object()])
def test_missing_is_none(v):
    assert to_float(v) is None


def test_numbers():
    assert to_float(3) == 3.0 and to_float("2.5") == 2.5
    assert not math.isnan(to_float(0.0))
