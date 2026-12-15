"""Revenue forecasting helpers (src/forecasting.py)."""
import numpy as np
import pandas as pd
import pytest

import forecasting


def months(start, n):
    return pd.date_range(start, periods=n, freq="MS")


def test_trim_drops_partial_first_and_last_month():
    """The first month (history starts mid-month) and the in-progress current month are removed."""
    idx = pd.to_datetime(["2025-08-01", "2025-09-01", "2025-10-01", "2026-07-01", "2026-08-01"])
    out = forecasting.trim_partial_months(pd.Series(range(5), index=idx))
    assert list(out.index.strftime("%Y-%m")) == ["2025-09", "2025-10", "2026-07"]


def test_trim_keeps_complete_months_untouched():
    """If the series has no partial months nothing is dropped."""
    idx = pd.to_datetime(["2025-10-01", "2025-11-01", "2026-06-01"])
    assert len(forecasting.trim_partial_months(pd.Series([1, 2, 3], index=idx))) == 3


def test_trim_never_looks_at_values():
    """Trimming depends on dates only - so it cannot leak the answer into the forecast."""
    idx = pd.to_datetime(["2025-08-01", "2025-09-01", "2026-08-01"])
    a = forecasting.trim_partial_months(pd.Series([1, 2, 3], index=idx))
    b = forecasting.trim_partial_months(pd.Series([9e9, -5, 0], index=idx))
    assert list(a.index) == list(b.index)


def test_moving_average_uses_last_three_months():
    """The baseline is the mean of the last 3 months."""
    s = pd.Series([1, 2, 3, 10, 20, 30], index=months("2025-01-01", 6))
    assert forecasting.moving_average_baseline(s) == pytest.approx(20.0)


def test_holt_continues_a_straight_line():
    """On a perfectly linear series Holt's trend model predicts the line's continuation."""
    s = pd.Series(np.arange(100, 100 + 10 * 12, 10, dtype=float), index=months("2025-01-01", 12))
    f = forecasting.forecast_holt(s, 3)
    assert len(f) == 3
    assert f.iloc[0] == pytest.approx(220, rel=0.03)
    assert f.is_monotonic_increasing


def test_holt_forecast_dates_follow_the_history():
    """Forecast months start right after the last actual month."""
    s = pd.Series(np.linspace(100, 200, 11), index=months("2025-09-01", 11))
    f = forecasting.forecast_holt(s, 3)
    assert f.index[0] == s.index[-1] + pd.offsets.MonthBegin(1)
