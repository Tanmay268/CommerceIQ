"""The whole AI agent, wired to the real dev database but driven by a scripted FakeLLM.
This tests everything *except* the language model: tool routing, guardrails, tracing, error recovery."""
import json

import pytest

from commerceiq_ai import agent as agent_mod
from commerceiq_ai.agent import Agent
from tests.helpers import FakeLLM, call, say


@pytest.fixture
def make(db_url):
    def _make(script, **kw):
        llm = FakeLLM(script)
        return Agent(llm, db_url=db_url, trace=False, **kw), llm
    return _make


def test_metric_question_end_to_end(make):
    """Model asks for the revenue metric -> real SQL runs -> model words the answer. The step list records what happened."""
    ag, llm = make([call("query_metric", metrics=["revenue"]), say("Total revenue is shown above.")])
    ans = ag.ask("What is total revenue?")
    assert ans.text == "Total revenue is shown above." and ans.error is None and ans.blocked_by is None
    assert [s.tool for s in ans.steps] == ["query_metric"] and ans.steps[0].ok and ans.steps[0].rows == 1
    assert ans.last_result.rows[0][0] > 0 and ans.usage.llm_calls == 2 and ans.usage.prompt_tokens == 20


def test_tool_output_is_fenced_as_untrusted_data_before_the_model_sees_it(make):
    """What goes back to the model is wrapped in <untrusted_data> tags."""
    ag, llm = make([call("query_metric", metrics=["orders"]), say("ok")])
    ag.ask("how many orders?")
    tool_msgs = [m for m in llm.calls[1] if m["role"] == "tool"]
    assert tool_msgs and tool_msgs[0]["content"].startswith("<untrusted_data")


def test_system_prompt_contains_data_range_rules_and_catalogue(make):
    """The prompt tells the model the data period, the rules, and the metric catalogue."""
    ag, _ = make([say("x")])
    p = ag.system_prompt
    assert "Data covers 20" in p and "RULES" in p and "METRIC CATALOGUE" in p and "return_rate_pct" in p and "customer_name is PII" in p


def test_unsafe_sql_from_the_model_is_blocked_and_model_can_recover(make):
    """If the model tries DROP TABLE the guardrail rejects it; the error is fed back and the agent continues."""
    ag, llm = make([call("run_sql", sql="DROP TABLE orders"), call("run_sql", sql="SELECT COUNT(*) AS n FROM orders"), say("There are orders.")])
    ans = ag.ask("count the orders")
    assert [s.ok for s in ans.steps] == [False, True] and "Only SELECT" in ans.steps[0].error and ans.text == "There are orders."


def test_pii_query_is_blocked_at_the_sql_layer(make):
    """Even if a question slips past the input filter, asking the database for customer names fails."""
    ag, _ = make([call("run_sql", sql="SELECT customer_name FROM customers"), say("I cannot do that.")])
    ans = ag.ask("count customers in each state")
    assert not ans.steps[0].ok and "personally identifying" in ans.steps[0].error


def test_blocked_questions_never_reach_the_model(make):
    """A write request is refused by the input filter; zero LLM calls are spent."""
    ag, llm = make([])
    ans = ag.ask("Delete all orders")
    assert ans.blocked_by == "input_guard" and "read-only" in ans.text and llm.calls == [] and ans.usage.llm_calls == 0


def test_email_or_phone_in_model_output_is_redacted(make):
    """If the model leaks an email or phone number, the user sees [redacted]."""
    ag, _ = make([say("Contact bob@example.com or 9876543210")])
    ans = ag.ask("what is the top category?")
    assert "bob@" not in ans.text and "9876543210" not in ans.text


def test_repeating_the_same_tool_call_is_stopped(make):
    """A model stuck in a loop gets told it already made this call, instead of hammering the database."""
    same = call("query_metric", metrics=["orders"])
    ag, _ = make([same, call("query_metric", metrics=["orders"]), say("done")])
    ans = ag.ask("orders?")
    assert [s.ok for s in ans.steps] == [True, False] and "already made this exact call" in ans.steps[1].error


def test_step_limit_forces_a_final_answer(make):
    """If the model keeps calling tools, after max_steps the agent forces it to answer from what it has."""
    script = [call("query_metric", metrics=["orders"], limit=n + 1) for n in range(3)] + [say("final answer")]
    ag, llm = make(script, max_steps=3)
    ans = ag.ask("keep going")
    assert ans.text == "final answer" and len(ans.steps) == 3
    assert "Step limit reached" in llm.calls[-1][-1]["content"]


def test_llm_outage_does_not_crash_the_agent(make):
    """If the model server is down the user gets a polite message and the error is recorded."""
    ag, _ = make([ConnectionError("boom")])
    ans = ag.ask("revenue?")
    assert "unavailable" in ans.text and ans.error.startswith("ConnectionError")


def test_history_is_passed_to_the_model(make):
    """Earlier conversation turns are included in the next request."""
    ag, llm = make([say("ok")])
    ag.ask("and by state?", history=[{"role": "user", "content": "revenue?"}, {"role": "assistant", "content": "54M"}])
    roles = [m["role"] for m in llm.calls[0]]
    assert roles == ["system", "user", "assistant", "user"]


def test_tracing_writes_one_json_line_per_question(make, tmp_path, monkeypatch):
    """With tracing on, each answer is appended as one JSON line (question, steps, tokens, latency)."""
    monkeypatch.setattr(agent_mod, "TRACE_FILE", tmp_path / "t" / "trace.jsonl")
    ag, _ = make([say("hi")])
    ag.trace = True
    ag.ask("hello there")
    line = json.loads((tmp_path / "t" / "trace.jsonl").read_text().splitlines()[0])
    assert line["question"] == "hello there" and line["answer"] == "hi" and "seconds" in line and "llm_calls" in line


def test_answer_as_dict_is_json_safe(make):
    """The Answer summary can be serialised (used by evals and the UI)."""
    ag, _ = make([call("query_metric", metrics=["orders"]), say("x")])
    json.dumps(ag.ask("orders?").as_dict(), default=str)


@pytest.mark.parametrize("cfg,tools", [
    ("full", ["query_metric", "run_sql"]), ("no_docs", ["query_metric", "run_sql"]),
    ("sql_docs", ["run_sql"]), ("sql_only", ["run_sql"]),
])
def test_ablation_configs_expose_the_right_tools(db_url, cfg, tools):
    """Each configuration offers its own tool set (search_docs is absent here because no document index is supplied)."""
    ag = Agent(FakeLLM([]), db_url=db_url, docs=None, config=cfg, trace=False)
    assert [s["function"]["name"] for s in ag.toolbox.schemas()] == tools


def test_sql_only_config_uses_the_schema_prompt(db_url):
    """The naive baseline gets only the schema (no metric catalogue), which is what the ablation study compares against."""
    ag = Agent(FakeLLM([]), db_url=db_url, config="sql_only", trace=False)
    assert "SCHEMA" in ag.system_prompt and "METRIC CATALOGUE" not in ag.system_prompt
