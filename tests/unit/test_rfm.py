"""RFM = Recency / Frequency / Monetary customer scoring (src/rfm.py).
Each customer gets a 1-5 score per dimension, then a business label such as 'Champions'."""
from datetime import date

import pandas as pd
import pytest

import rfm


def test_scores_split_ten_distinct_values_into_five_equal_bands():
    """10 different values -> two customers in each score band 1,1,2,2,3,3,4,4,5,5."""
    s = rfm.quintile_scores(pd.Series(range(1, 11)))
    assert s.tolist() == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]


def test_equal_values_always_get_equal_scores():
    """Two customers with the same value must never land in different bands (the old qcut bug)."""
    s = rfm.quintile_scores(pd.Series([1, 5, 5, 5, 5, 9, 12, 20]))
    assert s[1] == s[2] == s[3] == s[4]


def test_everyone_identical_scores_the_middle():
    """If every customer is the same there is no basis to rank them -> all get 3."""
    assert rfm.quintile_scores(pd.Series([7, 7, 7, 7])).tolist() == [3, 3, 3, 3]


def test_single_customer_scores_middle():
    """A single customer cannot be compared with anyone -> 3."""
    assert rfm.quintile_scores(pd.Series([42])).tolist() == [3]


def test_empty_input_returns_empty():
    """No customers -> no scores, and no crash."""
    assert rfm.quintile_scores(pd.Series([], dtype=float)).empty


def test_lower_is_better_flips_the_scale():
    """For recency, fewer days since the last order is better, so the smallest value gets 5."""
    s = rfm.quintile_scores(pd.Series(range(1, 11)), higher_is_better=False)
    assert s.iloc[0] == 5 and s.iloc[-1] == 1


@pytest.mark.parametrize("n", [1, 2, 7, 50, 333, 1000])
def test_scores_stay_between_1_and_5_and_never_decrease_with_value(n):
    """For any group size the score is always 1..5 and a bigger value never scores lower."""
    import numpy as np
    vals = pd.Series(np.random.default_rng(n).integers(0, max(3, n // 3), n))   # lots of ties
    s = rfm.quintile_scores(vals)
    assert s.between(1, 5).all()
    order = vals.sort_values().index
    assert s.loc[order].is_monotonic_increasing


@pytest.mark.parametrize("r,f,m,expected", [
    (5, 5, 5, "Champions"), (4, 4, 4, "Champions"),
    (3, 4, 1, "Loyal Customers"), (5, 4, 3, "Loyal Customers"),
    (5, 1, 1, "New Customers"), (4, 2, 5, "New Customers"),
    (3, 2, 3, "Potential Loyalists"),
    (1, 5, 5, "Can't Lose Them"), (2, 4, 4, "Can't Lose Them"),
    (2, 3, 1, "At Risk"), (1, 2, 5, "At Risk"),
    (3, 1, 1, "Need Attention"), (4, 3, 1, "Need Attention"),
    (1, 1, 1, "Lost Customers"), (2, 1, 5, "Lost Customers"),
])
def test_segment_rules(r, f, m, expected):
    """Hand-picked (R,F,M) score triples map to the documented business segment."""
    assert rfm.segment_customer({"r_score": r, "f_score": f, "m_score": m}) == expected


def test_every_possible_score_triple_gets_a_valid_segment():
    """All 125 combinations of (R,F,M) produce one of the 8 known segments - nobody falls through."""
    for r in range(1, 6):
        for f in range(1, 6):
            for m in range(1, 6):
                assert rfm.segment_customer({"r_score": r, "f_score": f, "m_score": m}) in rfm.SEGMENTS


def _orders():
    return pd.DataFrame({
        "customer_id": ["A", "A", "B", "C"],
        "order_date": ["2026-08-20", "2026-08-01", "2026-01-01", "2026-06-01"],
        "revenue": [100.0, 50.555, 10.0, 70.0],
    })


def test_build_rfm_computes_recency_frequency_monetary():
    """Recency = days since last order, frequency = number of orders, monetary = total revenue (rounded to 2dp)."""
    out = rfm.build_rfm(_orders(), analysis_date=date(2026, 8, 21)).set_index("customer_id")
    assert out.loc["A", "recency_days"] == 1
    assert out.loc["A", "frequency"] == 2
    assert out.loc["A", "monetary"] == pytest.approx(150.56)
    assert out.loc["B", "recency_days"] == (date(2026, 8, 21) - date(2026, 1, 1)).days


def test_build_rfm_has_one_row_per_customer_and_expected_columns():
    """Output has exactly the columns the database table expects, one row per customer."""
    out = rfm.build_rfm(_orders())
    assert list(out.columns) == rfm.COLUMNS
    assert out["customer_id"].is_unique and len(out) == 3


def test_build_rfm_best_recent_customer_gets_top_recency_score():
    """The customer who ordered most recently has the best recency score."""
    out = rfm.build_rfm(_orders()).set_index("customer_id")
    assert out.loc["A", "r_score"] > out.loc["B", "r_score"]


def test_build_rfm_empty_orders_gives_empty_frame_with_columns():
    """No orders at all -> empty table with the right columns (not an exception)."""
    out = rfm.build_rfm(pd.DataFrame(columns=["customer_id", "order_date", "revenue"]))
    assert out.empty and list(out.columns) == rfm.COLUMNS


def test_build_rfm_does_not_modify_the_input():
    """The function is pure: the caller's DataFrame is left untouched."""
    df = _orders()
    before = df.copy()
    rfm.build_rfm(df)
    pd.testing.assert_frame_equal(df, before)


def test_identical_customers_land_in_identical_segments():
    """Customers with identical behaviour must receive an identical segment."""
    df = pd.DataFrame({"customer_id": ["X", "Y", "Z"], "order_date": ["2026-08-01"] * 3, "revenue": [20.0] * 3})
    out = rfm.build_rfm(df)
    assert out["rfm_segment"].nunique() == 1
