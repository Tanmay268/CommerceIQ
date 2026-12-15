"""The evaluation scorer (evals/scoring.py) decides whether an AI answer is right.
If the scorer were wrong, every AI accuracy number would be wrong - so it is tested directly."""
from types import SimpleNamespace

import pytest

from commerceiq_ai.guardrails import QueryResult
from evals import scoring as sc


@pytest.mark.parametrize("text,expected", [
    ("Revenue was ₹54,036,430", [54036430.0]),
    ("about 54.0M in sales", [54_000_000.0]),
    ("12 lakh and 3 crore", [1_200_000.0, 30_000_000.0]),
    ("return rate 5.92%", [5.92]),
    ("2.5k orders", [2500.0]),
])
def test_parse_numbers_understands_formats(text, expected):
    """Commas, currency signs and K/M/lakh/crore suffixes are all converted to plain numbers."""
    assert [v for v, _ in sc.parse_numbers(text)] == pytest.approx(expected)


def test_integer_answers_must_match_exactly():
    """Counts must be exact: 4987 matches, 4988 does not."""
    assert sc.num_match(4987, 4987) and not sc.num_match(4987, 4988)


def test_decimals_allow_tiny_rounding_only():
    """Non-integer answers may differ by 0.2% / one decimal place, not more."""
    assert sc.num_match(5.923, 5.9) and sc.num_match(1_000_000.5, 1_000_900) and not sc.num_match(1_000_000.5, 1_100_000)


def test_score_text_requires_all_numbers_entities_and_groups():
    """An answer is correct only if every required number, name and 'any-of' group is present."""
    expect = {"numbers": [100.0], "entities": ["Electronics"], "any_of": [["lowest", "least"]]}
    assert sc.score_text(expect, "Electronics had the lowest at 100")["correct"]
    assert not sc.score_text(expect, "Electronics had the lowest at 200")["correct"]
    assert not sc.score_text(expect, "Fashion had the lowest at 100")["correct"]
    assert not sc.score_text(expect, "Electronics at 100")["correct"]
    assert not sc.score_text(expect, "")["correct"]


def test_negative_expected_value_needs_a_direction_word():
    """A -15% change is only correct if the answer also says it went down."""
    expect = {"numbers": [-15.0], "entities": [], "any_of": []}
    assert sc.score_text(expect, "Revenue fell by 15%")["correct"]
    assert not sc.score_text(expect, "Revenue changed by 15%")["correct"]


def _res(rows, cols=("name", "value")):
    return [SimpleNamespace(result=QueryResult(list(cols), rows, False, ""))]


def test_score_execution_checks_the_tool_results_not_the_wording():
    """Execution accuracy: did the database result itself contain the expected values?"""
    expect = {"numbers": [250.5], "entities": ["Kerala"]}
    assert sc.score_execution(expect, _res([["Kerala", 250.5]]))
    assert not sc.score_execution(expect, _res([["Goa", 250.5]]))
    assert not sc.score_execution(expect, _res([["Kerala", 999.0]]))
    assert not sc.score_execution(expect, [])


def test_ungrounded_numbers_flags_invented_figures():
    """A number in the answer that is in no tool result is reported as a possible hallucination."""
    results = _res([["x", 54036430.0]])
    assert sc.ungrounded_numbers("Revenue is 54,036,430", "revenue?", results) == []
    assert sc.ungrounded_numbers("Revenue is 99,999,999", "revenue?", results) == [99999999.0]


def test_ungrounded_ignores_years_small_numbers_and_numbers_from_the_question():
    """Years, day-of-month style numbers and figures the user typed themselves are not 'hallucinations'."""
    results = _res([["x", 10.0]])
    assert sc.ungrounded_numbers("In 2026 on day 15 the value was 10", "q", results) == []
    assert sc.ungrounded_numbers("above 5000 is high", "orders above 5000?", results) == []
