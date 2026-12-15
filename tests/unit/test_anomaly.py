"""Anomaly detection maths (commerceiq_ai/anomaly.py). We build fake weekly series with a known
spike (or none) and check the detector reacts correctly - no database needed."""
import numpy as np
import pandas as pd
import pytest

from commerceiq_ai import anomaly as an

WEEKS = pd.date_range("2026-01-05", periods=20, freq="W-MON")


def fake_series(values_by_metric):
    """Replacement for anomaly._series that returns our synthetic weekly data."""
    df = pd.DataFrame(values_by_metric, index=WEEKS)
    return lambda url, base, metrics, dim=None: df[metrics]


@pytest.fixture
def orders_watch():
    return [an.Watch("orders", "sales", "robust", (), label="Orders")]


@pytest.fixture
def rate_watch():
    return [an.Watch("return_rate_pct", "sales", "rate", (), num="returned_orders", den="orders", label="Return rate")]


def steady(n=20, base=100, jitter=3, seed=0):
    return base + np.random.default_rng(seed).integers(-jitter, jitter + 1, n).astype(float)


def test_robust_z_is_zero_for_a_typical_value():
    """A value equal to the recent median scores z = 0."""
    z, med = an._robust_z(np.array([98, 100, 102, 100, 99, 101.0]), 100.0, 0.08)
    assert z == pytest.approx(0) and med == 100


def test_robust_z_grows_with_distance_and_respects_noise_floor():
    """A jump of 50% on a stable series is huge; the noise floor stops a perfectly flat series giving infinite z."""
    z_big, _ = an._robust_z(np.array([100.0] * 12), 150.0, 0.08)
    assert z_big == pytest.approx(50 / 8)                         # scale = 8% of the median
    z_small, _ = an._robust_z(np.array([100.0] * 12), 101.0, 0.08)
    assert abs(z_small) < 1


def test_binomial_z_detects_a_rate_jump_and_ignores_noise():
    """5% -> 15% on 200 orders is far outside binomial noise; 5% -> 5.5% is not."""
    z_hi, p0 = an._binom_z(np.full(12, 10.0), np.full(12, 200.0), 30.0, 200.0)
    z_lo, _ = an._binom_z(np.full(12, 10.0), np.full(12, 200.0), 11.0, 200.0)
    assert p0 == pytest.approx(0.05) and z_hi > 6 and abs(z_lo) < 1


@pytest.mark.parametrize("num_w,den_w,den", [(np.zeros(12), np.full(12, 100.0), 100.0), (np.full(12, 100.0), np.full(12, 100.0), 100.0), (np.ones(12), np.ones(12), 0.0)])
def test_binomial_z_degenerate_cases_return_zero(num_w, den_w, den):
    """Rates of exactly 0%, exactly 100%, or a week with no observations give z = 0 (no division errors)."""
    assert an._binom_z(num_w, den_w, 5.0, den)[0] == 0.0


def test_spike_in_orders_is_found(monkeypatch, orders_watch):
    """A week with 3x the usual orders is reported as an 'up' anomaly on exactly that week."""
    v = steady(); v[16] = 300.0
    monkeypatch.setattr(an, "_series", fake_series({"orders": v}))
    f = an.detect("x", watches=orders_watch, seg_threshold=None)
    assert len(f) == 1 and f[0].week == WEEKS[16].strftime("%Y-%m-%d") and f[0].direction == "up" and f[0].change_pct > 100


def test_drop_in_orders_is_found(monkeypatch, orders_watch):
    """A collapse to 20 orders is reported as 'down'."""
    v = steady(); v[15] = 20.0
    monkeypatch.setattr(an, "_series", fake_series({"orders": v}))
    f = an.detect("x", watches=orders_watch, seg_threshold=None)
    assert [x.direction for x in f] == ["down"]


def test_normal_noise_produces_no_alerts(monkeypatch, orders_watch):
    """The detector stays quiet on ordinary random variation - checked over 25 random series."""
    for seed in range(25):
        monkeypatch.setattr(an, "_series", fake_series({"orders": steady(seed=seed)}))
        assert an.detect("x", watches=orders_watch, seg_threshold=None) == [], seed


def test_small_but_statistically_significant_change_is_ignored(monkeypatch, orders_watch):
    """A 10% shift is below the 15% minimum effect, so it is not worth an alert."""
    v = np.full(20, 1000.0); v[16] = 1100.0
    monkeypatch.setattr(an, "_series", fake_series({"orders": v}))
    assert an.detect("x", watches=orders_watch, seg_threshold=None) == []


def test_rate_anomaly_is_found(monkeypatch, rate_watch):
    """A return rate that jumps from ~5% to 15% in one week is flagged."""
    den = np.full(20, 200.0); num = np.full(20, 10.0); num[17] = 30.0
    monkeypatch.setattr(an, "_series", fake_series({"returned_orders": num, "orders": den}))
    f = an.detect("x", watches=rate_watch, seg_threshold=None)
    assert len(f) == 1 and f[0].week == WEEKS[17].strftime("%Y-%m-%d") and f[0].value == pytest.approx(15.0)


def test_nothing_is_flagged_before_the_lookback_window_fills(monkeypatch, orders_watch):
    """A spike in the first 12 weeks has no baseline to compare with, so it cannot be flagged."""
    v = steady(); v[5] = 500.0
    monkeypatch.setattr(an, "_series", fake_series({"orders": v}))
    assert an.detect("x", watches=orders_watch, seg_threshold=None) == []


def test_findings_are_sorted_strongest_first(monkeypatch, orders_watch):
    """When there are several anomalies the most extreme comes first."""
    v = steady(); v[14] = 180.0; v[18] = 600.0
    monkeypatch.setattr(an, "_series", fake_series({"orders": v}))
    f = an.detect("x", watches=orders_watch, seg_threshold=None)
    assert len(f) == 2 and abs(f[0].z) >= abs(f[1].z) and f[0].week == WEEKS[18].strftime("%Y-%m-%d")


@pytest.mark.parametrize("z,sev", [(3.6, "low"), (-4.6, "medium"), (7.0, "high")])
def test_severity_bands(z, sev):
    """|z| < 4.5 is low, 4.5-6 medium, 6+ high (sign is irrelevant)."""
    assert an.Finding("m", "M", "2026-01-01", 1, 1, 0, z, "up").severity == sev


def test_summary_text_contains_the_key_numbers():
    """The plain-English summary mentions the value, the % change, direction and the main driver."""
    f = an.Finding("orders", "Orders", "2026-03-02", 300.0, 100.0, 200.0, 8.0, "up",
                   drivers=[an.Driver("category", "Home", 7.0, 250.0, 80.0, 85.0)])
    s = f.summary()
    assert "300.00" in s and "200% above" in s and "category = Home" in s and "85% of the total change" in s


def test_segment_scope_summary_says_total_was_normal():
    """A finding where only one segment moved explains that the overall business looked normal."""
    s = an.Finding("orders", "Orders", "2026-03-02", 100.0, 100.0, 0.0, 5.0, "up", scope="segment").summary()
    assert "within normal range" in s


def test_narrate_falls_back_to_the_template_without_or_with_a_broken_llm():
    """No LLM, or an LLM that errors -> the statistical summary is used. An LLM that answers -> its text is used."""
    f = an.Finding("orders", "Orders", "2026-03-02", 300.0, 100.0, 200.0, 8.0, "up")
    class Boom:
        def chat(self, *a, **k): raise RuntimeError("down")
    class Fine:
        def chat(self, *a, **k):
            from commerceiq_ai.llm import Completion
            return Completion("Orders spiked.")
    assert an.narrate(f) == f.summary() and an.narrate(f, Boom()) == f.summary() and an.narrate(f, Fine()) == "Orders spiked."


def test_as_dict_is_json_serialisable():
    """Findings can be saved/sent as JSON (used by the dashboard and the MCP server)."""
    import json
    d = an.Finding("m", "M", "w", 1.0, 1.0, 0.0, 1.0, "up", drivers=[an.Driver("d", "v", 1.0, 1.0, 1.0, None)]).as_dict()
    json.dumps(d)
    assert d["severity"] == "low" and d["drivers"][0]["value"] == "v"
