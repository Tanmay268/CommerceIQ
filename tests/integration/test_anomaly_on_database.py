"""Anomaly detector on the real dev data, plus a fault-injection test: we plant a fake collapse in a
COPY of the data and confirm the detector notices and blames the right segment."""
import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from commerceiq_ai import anomaly as an


def test_clean_data_raises_no_false_alarms(db_url):
    """On the untouched data the detector reports nothing (it is tuned to be quiet)."""
    assert an.detect(db_url) == []


def test_weekly_series_have_only_complete_weeks(db_url):
    """Partial first/last weeks are dropped so they cannot look like a fake dip."""
    weeks = an._complete_weeks(db_url, "sales")
    assert len(weeks) > 40 and (weeks.dayofweek == 0).all()
    s = an._series(db_url, "sales", ["orders"])
    assert list(s.index) == list(weeks) and (s["orders"] >= 0).all()


def test_weekly_orders_sum_to_the_total_over_complete_weeks(db_url):
    """Sum of weekly order counts equals the completed orders in those weeks."""
    from commerceiq_ai.guardrails import execute_readonly
    weeks = an._complete_weeks(db_url, "sales")
    total = execute_readonly(db_url, f"SELECT COUNT(*) FROM orders WHERE order_status <> 'Cancelled' AND order_date BETWEEN '{weeks[0].date()}' AND '{(weeks[-1] + pd.Timedelta(days=6)).date()}'").rows[0][0]
    assert an._series(db_url, "sales", ["orders"])["orders"].sum() == total


def test_run_watch_on_clean_data_is_empty(db_url):
    """The end-to-end watch (detect + investigate + narrate) returns an empty list when nothing is wrong."""
    assert an.run_watch(db_url) == []


@pytest.fixture
def poisoned_db(scratch_db):
    """A scratch copy of the DB that the test is free to damage."""
    return scratch_db


def test_detector_finds_a_planted_collapse_and_blames_the_right_segments(poisoned_db):
    """Plant: wipe out every NON-Electronics order in one week (orders fall ~80%). The detector must flag that week as 'down'
    and its blame must land on the categories we removed, never on Electronics (which did not change)."""
    weeks = an._complete_weeks(poisoned_db, "sales")
    target = weeks[-4]
    eng = create_engine(poisoned_db)
    victims = """(SELECT o.order_id FROM orders o JOIN products p USING (product_id)
                  WHERE p.category <> 'Electronics' AND o.order_date >= :a AND o.order_date < :b)"""
    with eng.begin() as c:
        for table in ("returns", "payments", "orders"):          # children first (foreign keys)
            c.execute(text(f"DELETE FROM {table} WHERE order_id IN {victims}"), {"a": target.date(), "b": (target + pd.Timedelta(days=7)).date()})
    found = [an.investigate(poisoned_db, f) for f in an.detect(poisoned_db)]
    hit = [f for f in found if f.week == target.strftime("%Y-%m-%d") and f.metric == "orders"]
    assert hit, f"planted collapse was not detected; found {[(f.metric, f.week) for f in found]}"
    f = hit[0]
    assert f.direction == "down" and f.change_pct < -50 and f.severity == "high"
    blamed = {d.value for d in f.drivers if d.dimension == "category"}
    assert blamed and "Electronics" not in blamed and blamed <= {"Toys", "Sports", "Home", "Fashion", "Beauty"}
    assert "below" in f.summary()
    eng.dispose()


def test_weeks_other_than_the_planted_one_stay_quiet(poisoned_db):
    """Fault injection must not cause stray alerts in neighbouring weeks (checks for false positives next to a real anomaly)."""
    weeks = an._complete_weeks(poisoned_db, "sales")
    target = weeks[-4]
    eng = create_engine(poisoned_db)
    with eng.begin() as c:
        for table in ("returns", "payments", "orders"):
            c.execute(text(f"DELETE FROM {table} WHERE order_id IN (SELECT order_id FROM orders WHERE order_date >= :a AND order_date < :b)"),
                      {"a": target.date(), "b": (target + pd.Timedelta(days=7)).date()})
    flagged = {(f.metric, f.week) for f in an.detect(poisoned_db) if f.metric == "orders"}
    assert ("orders", target.strftime("%Y-%m-%d")) in flagged
    assert all(w == target.strftime("%Y-%m-%d") for m, w in flagged)
    eng.dispose()
