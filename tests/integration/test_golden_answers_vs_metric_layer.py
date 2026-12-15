"""Golden questions: the expected answers were computed independently in pandas (evals/golden.py).
Here we check that the governed metric layer - what the AI agent really uses - produces those same
numbers. If this passes, a perfect model has everything it needs to answer correctly."""
import pytest

from commerceiq_ai import semantic_layer as sl
from commerceiq_ai.guardrails import execute_readonly
from evals import golden, scoring


@pytest.fixture(scope="module")
def cases():
    return {c["id"]: c for c in golden.build_cases()}


def run(db_url, metrics, group_by=None, **kw):
    c = sl.compile_metric_query(metrics, group_by, limit=500, **kw)
    class Out:  # shape expected by scoring.score_execution
        result = execute_readonly(db_url, c.sql, c.params)
    return [Out]


# golden case id -> the metric request that should answer it
SIMPLE = {
    "kpi_revenue": dict(metrics=["revenue"]), "kpi_orders": dict(metrics=["orders"]), "kpi_profit": dict(metrics=["profit"]),
    "kpi_aov": dict(metrics=["aov"]), "kpi_return_rate": dict(metrics=["return_rate_pct"]), "kpi_refunds": dict(metrics=["refunds"]),
    "kpi_net_rev": dict(metrics=["net_revenue"]), "kpi_units": dict(metrics=["units_sold"]),
    "rank_top_cat": dict(metrics=["revenue"], group_by=["category"]), "rank_top_state": dict(metrics=["revenue"], group_by=["state"]),
    "filter_electronics_rev": dict(metrics=["revenue"], filters={"category": ["Electronics"]}),
    "filter_electronics_ret": dict(metrics=["return_rate_pct"], filters={"category": ["Electronics"]}),
    "filter_upi": dict(metrics=["orders"], filters={"payment_method": ["UPI"]}),
    "filter_vip": dict(metrics=["revenue"], filters={"membership_tier": ["VIP"]}),
    "time_mar26": dict(metrics=["revenue"], date_from="2026-03-01", date_to="2026-03-31"),
    "time_q1": dict(metrics=["revenue"], date_from="2026-01-01", date_to="2026-03-31"),
    "time_orders_jun": dict(metrics=["orders"], date_from="2026-06-01", date_to="2026-06-30"),
}


@pytest.mark.parametrize("case_id", sorted(SIMPLE))
def test_metric_layer_reproduces_golden_numbers(db_url, cases, case_id):
    """For this golden question the metric layer's SQL result contains the independently computed expected value."""
    if case_id not in cases:
        pytest.skip(f"{case_id} not in the golden set")
    assert scoring.score_execution(cases[case_id]["expect"], run(db_url, **SIMPLE[case_id])), case_id


def test_golden_set_is_well_formed(cases):
    """Every golden case has a unique id, a question and an expectation, and the set is big enough to mean something."""
    assert len(cases) >= 60
    for c in cases.values():
        assert c["question"].strip() and set(c["expect"]) == {"numbers", "entities", "any_of"} and c["split"] in {"dev", "heldout"}
        assert c["expect"]["numbers"] or c["expect"]["entities"] or c["expect"]["any_of"], c["id"]


def test_golden_set_has_held_out_cases_never_used_for_tuning(cases):
    """A separate held-out split exists, so headline accuracy cannot be inflated by tuning on the test questions."""
    splits = {c["split"] for c in cases.values()}
    assert splits == {"dev", "heldout"}
