"""The governed metric layer (commerceiq_ai/semantic_layer.py): turns a structured request into SQL.
These tests only inspect the generated SQL text - the integration tests run it on a real database."""
import pytest

from commerceiq_ai import guardrails as g
from commerceiq_ai import semantic_layer as sl


def test_single_metric_has_no_group_by_and_default_limit():
    """Asking for one overall number produces no GROUP BY and the default LIMIT of 50."""
    c = sl.compile_metric_query(["revenue"])
    outer_query = c.sql.split(") f", 1)[1]            # ignore the GROUP BY inside the base data-set subquery
    assert "GROUP BY" not in outer_query and c.sql.rstrip().endswith("LIMIT 50")
    assert c.base == "sales" and c.params == {}


def test_time_dimension_sorts_oldest_first():
    """Trends (month/week/date) are ordered chronologically, ranking questions by the metric descending."""
    assert "ORDER BY month ASC" in sl.compile_metric_query(["revenue"], ["month"]).sql
    assert "ORDER BY revenue DESC" in sl.compile_metric_query(["revenue"], ["category"]).sql


def test_filters_become_bound_parameters_never_inlined_text():
    """User-supplied filter values travel as bind parameters, so they cannot inject SQL."""
    evil = "x'; DROP TABLE orders; --"
    c = sl.compile_metric_query(["revenue"], filters={"category": [evil]})
    assert evil not in c.sql and evil in c.params.values()


def test_filter_matching_is_case_insensitive():
    """'electronics' and 'Electronics' must match the same rows."""
    assert "LOWER(" in sl.compile_metric_query(["revenue"], filters={"category": ["electronics"]}).sql


def test_scalar_filter_value_is_accepted():
    """A single value (not a list) is fine."""
    assert sl.compile_metric_query(["revenue"], filters={"state": "Kerala"}).params == {"f0_0": "Kerala"}


def test_string_metric_is_accepted():
    """The model sometimes sends 'revenue' instead of ['revenue']."""
    assert sl.compile_metric_query("revenue").metrics == ["revenue"]


@pytest.mark.parametrize("limit,expected", [(None, 50), (0, 50), (-5, 1), (7, 7), (99999, 500), ("12", 12)])
def test_limit_is_clamped(limit, expected):
    """LIMIT is forced into 1..500 so the model cannot request an unbounded result."""
    assert sl.compile_metric_query(["revenue"], ["category"], limit=limit).sql.rstrip().endswith(f"LIMIT {expected}")


def test_dates_are_validated_and_parameterised():
    """Only YYYY-MM-DD dates are accepted; they become bind parameters."""
    c = sl.compile_metric_query(["revenue"], date_from="2026-01-01", date_to="2026-01-31")
    assert c.params == {"date_from": "2026-01-01", "date_to": "2026-01-31"}
    with pytest.raises(sl.MetricError, match="YYYY-MM-DD"):
        sl.compile_metric_query(["revenue"], date_from="01/01/2026")
    with pytest.raises(sl.MetricError):
        sl.compile_metric_query(["revenue"], date_to="2026-01-01; DROP TABLE orders")


def test_campaign_metrics_use_date_overlap_not_a_single_date():
    """Campaigns run over a period, so a date window matches any campaign that overlaps it."""
    c = sl.compile_metric_query(["spend"], date_from="2026-02-01", date_to="2026-02-28")
    assert "start_date" in c.sql and ":date_from" in c.sql and ":date_to" in c.sql


@pytest.mark.parametrize("kwargs,message", [
    (dict(metrics=[]), "at least one metric"),
    (dict(metrics=["not_a_metric"]), "Unknown metric"),
    (dict(metrics=["revenue", "spend"]), "different data sets"),
    (dict(metrics=["revenue"], group_by=["nonsense"]), "not a dimension"),
    (dict(metrics=["revenue"], filters={"nonsense": ["x"]}), "not a dimension"),
    (dict(metrics=["revenue"], group_by=["category", "state", "month", "brand"]), "At most 3"),
    (dict(metrics=["revenue"], order_by="bogus"), "order_by"),
    (dict(metrics=["revenue"], limit="abc"), "integer"),
    (dict(metrics=["revenue"], group_by="category"), "list"),
])
def test_bad_requests_get_a_helpful_error(kwargs, message):
    """Invalid requests raise MetricError with a message the model can use to correct itself."""
    with pytest.raises(sl.MetricError, match=message):
        sl.compile_metric_query(**kwargs)


def test_catalog_is_consistent():
    """Every metric has a base, unit, description; no placeholder like {name} is left unexpanded."""
    for base in sl.describe_catalog():
        assert base["dimensions"] and base["metrics"]
        for m in base["metrics"]:
            assert m["unit"] and m["description"]
    for metric in sl.all_metrics():
        c = sl.compile_metric_query([metric])
        assert "{" not in c.sql, metric


def test_metric_names_are_unique_across_data_sets():
    """A metric name must mean one thing only (otherwise 'revenue' could silently differ)."""
    names = [m["name"] for b in sl.describe_catalog() for m in b["metrics"]]
    assert len(names) == len(set(names))


def test_every_metric_every_dimension_passes_the_sql_guardrail():
    """Every SQL string the layer can generate is accepted by the safety validator - so the two layers never disagree."""
    n = 0
    for metric, base in sl.all_metrics().items():
        dims = next(b["dimensions"] for b in sl.describe_catalog() if b["base"] == base)
        for d in [None] + dims:
            c = sl.compile_metric_query([metric], [d] if d else None, filters={dims[0]: ["x"]})
            assert g.validate_sql(c.sql)
            n += 1
    assert n > 100


def test_dimension_helpers():
    """base_of_dimension picks the data set; unknown dimension raises; distinct_values_sql is a plain SELECT."""
    assert sl.base_of_dimension("category") == "sales"
    assert sl.base_of_dimension("channel", prefer="sessions") == "sessions"
    with pytest.raises(sl.MetricError):
        sl.base_of_dimension("zzz")
    assert g.validate_sql(sl.distinct_values_sql("sales", "category"))


def test_prompt_catalogue_mentions_every_metric():
    """The text shown to the model lists all metrics, so it cannot be unaware of one."""
    text = sl.catalog_for_prompt()
    assert all(m in text for m in sl.all_metrics())
