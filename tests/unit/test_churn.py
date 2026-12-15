"""Churn / risk tiers (src/churn.py): a simple rule on days since last order and order count."""
import numpy as np
import pandas as pd
import pytest

import churn


def tier(days, orders):
    return churn.classify(pd.Series({"days_since_last_order": days, "total_orders": orders}))


@pytest.mark.parametrize("days,orders,expected", [
    (np.nan, 0, "Never Purchased"),
    (0, 1, "Active"), (30, 1, "Active"),          # 30 is still active
    (31, 1, "Watch"), (90, 5, "Watch"),           # exactly 90 days is not yet 'At Risk'
    (91, 3, "At Risk"), (91, 2, "Watch"),         # At Risk needs 3+ orders
    (180, 3, "At Risk"),                          # exactly 180 is not yet 'Lost'
    (181, 1, "Lost"), (181, 10, "Lost"),          # Lost wins over At Risk
    (400, 0, "Lost"),
])
def test_boundaries(days, orders, expected):
    """The thresholds (30 / 90 / 180 days, 3 orders) behave exactly on both sides of every boundary."""
    assert tier(days, orders) == expected


def test_thresholds_are_the_documented_ones():
    """Guards against someone silently changing the business rule constants."""
    assert (churn.ACTIVE_MAX_DAYS, churn.AT_RISK_MIN_DAYS, churn.AT_RISK_MIN_ORDERS, churn.LOST_MIN_DAYS) == (30, 90, 3, 180)


def test_every_day_count_gets_a_known_tier():
    """Sweeping 0..400 days and 0..6 orders never yields an unexpected label."""
    allowed = {"Active", "Watch", "At Risk", "Lost"}
    assert {tier(d, o) for d in range(0, 401) for o in range(0, 7)} == allowed
