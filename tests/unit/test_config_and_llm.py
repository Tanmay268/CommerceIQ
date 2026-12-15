"""LLM configuration (commerceiq_ai/config.py) and the thin OpenAI wrapper (commerceiq_ai/llm.py).
No network: the OpenAI client is replaced by a stub."""
from types import SimpleNamespace as NS

import pytest

from commerceiq_ai import config
from commerceiq_ai.llm import LLM, Usage, _parse_args

ENV = ["AI_PROVIDER", "LLM_MODEL", "LLM_BASE_URL", "LLM_API_KEY", "GITHUB_TOKEN", "GROQ_API_KEY", "AZURE_OPENAI_ENDPOINT",
       "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT", "EMBED_BASE_URL", "EMBED_MODEL", "AI_DATABASE_URL", "DATABASE_URL",
       "POSTGRES_URL", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "POSTGRES_HOST", "POSTGRES_PORT"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)


def test_default_is_free_local_ollama():
    """With nothing configured the app uses a local Ollama model - no paid API needed."""
    c = config.load_llm_config()
    assert c.provider == "ollama" and c.is_local and c.model == "qwen3:8b" and "11434" in c.base_url


def test_hosted_provider_without_key_fails_with_clear_message(monkeypatch):
    """Choosing GitHub Models without a token gives a clear error, not a confusing crash later."""
    monkeypatch.setenv("AI_PROVIDER", "github")
    with pytest.raises(RuntimeError, match="not fully configured"):
        config.load_llm_config()


def test_hosted_provider_with_key(monkeypatch):
    """With a token the GitHub preset is complete and is not 'local'."""
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    c = config.load_llm_config("github")
    assert c.api_key == "t" and not c.is_local and c.base_url.startswith("https://")


def test_environment_overrides_preset(monkeypatch):
    """LLM_MODEL / LLM_BASE_URL / LLM_API_KEY override the preset; the model argument beats the environment."""
    monkeypatch.setenv("LLM_MODEL", "m1"); monkeypatch.setenv("LLM_BASE_URL", "http://x/v1"); monkeypatch.setenv("LLM_API_KEY", "k")
    c = config.load_llm_config("groq")
    assert (c.model, c.base_url, c.api_key) == ("m1", "http://x/v1", "k")
    assert config.load_llm_config("groq", model="m2").model == "m2"


def test_azure_builds_endpoint_and_needs_deployment(monkeypatch):
    """Azure's URL and model come from the endpoint and deployment variables."""
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://r.openai.azure.com/"); monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")
    with pytest.raises(RuntimeError):
        config.load_llm_config("azure")
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT", "dep")
    c = config.load_llm_config("azure")
    assert c.base_url == "https://r.openai.azure.com/openai/v1/" and c.model == "dep"


def test_database_url_precedence(monkeypatch):
    """AI_DATABASE_URL (read-only role) wins over DATABASE_URL, which wins over POSTGRES_*."""
    for k, v in dict(POSTGRES_USER="u", POSTGRES_PASSWORD="p", POSTGRES_DB="d").items():
        monkeypatch.setenv(k, v)
    assert config.database_url() == "postgresql+psycopg2://u:p@localhost:5432/d"
    monkeypatch.setenv("DATABASE_URL", "db://plain")
    assert config.database_url() == "db://plain"
    monkeypatch.setenv("AI_DATABASE_URL", "db://readonly")
    assert config.database_url() == "db://readonly"


def test_parse_args_is_forgiving():
    """Broken or non-object tool arguments from a small model become {} instead of crashing."""
    assert _parse_args('{"a": 1}') == {"a": 1} and _parse_args({"b": 2}) == {"b": 2}
    assert _parse_args("not json") == {} and _parse_args("[1,2]") == {} and _parse_args(None) == {}


def test_usage_adds_up():
    """Token and time counters accumulate across calls."""
    u = Usage(1, 2, 1, 0.5); u.add(Usage(10, 20, 1, 1.5))
    assert (u.prompt_tokens, u.completion_tokens, u.llm_calls, u.llm_seconds) == (11, 22, 2, 2.0)


def _llm_returning(message, usage=NS(prompt_tokens=7, completion_tokens=3), finish="stop"):
    llm = LLM(config.load_llm_config())
    resp = NS(choices=[NS(message=message, finish_reason=finish)], usage=usage)
    seen = {}
    def create(**kw):
        seen.update(kw); return resp
    llm.client = NS(chat=NS(completions=NS(create=create)))
    return llm, seen


def test_chat_strips_hidden_thinking_and_reports_usage():
    """<think>...</think> reasoning is removed from the answer; token counts are recorded."""
    llm, _ = _llm_returning(NS(content="<think>secret reasoning</think>The answer is 4.", tool_calls=None))
    out = llm.chat([{"role": "user", "content": "2+2"}])
    assert out.content == "The answer is 4." and out.usage.prompt_tokens == 7 and out.usage.completion_tokens == 3 and out.usage.llm_calls == 1


def test_chat_parses_native_tool_calls():
    """A native tool call is returned with its JSON arguments decoded."""
    tc = NS(id="1", function=NS(name="run_sql", arguments='{"sql": "select 1"}'))
    llm, seen = _llm_returning(NS(content=None, tool_calls=[tc]), finish="tool_calls")
    out = llm.chat([], tools=[{"type": "function"}])
    assert out.tool_calls[0].name == "run_sql" and out.tool_calls[0].arguments == {"sql": "select 1"} and "tools" in seen


def test_chat_recovers_tool_calls_printed_as_text():
    """Some small models print <tool_call>{...}</tool_call> as text; we still run the tool and remove the tag from the answer."""
    text = 'Let me check. <tool_call>{"name": "query_metric", "arguments": {"metrics": ["revenue"]}}</tool_call>'
    llm, _ = _llm_returning(NS(content=text, tool_calls=None))
    out = llm.chat([])
    assert out.tool_calls[0].name == "query_metric" and out.tool_calls[0].arguments == {"metrics": ["revenue"]}
    assert "<tool_call>" not in out.content


def test_chat_ignores_malformed_text_tool_call():
    """Invalid JSON inside a text tool-call is skipped rather than raising."""
    llm, _ = _llm_returning(NS(content="<tool_call>{not json}</tool_call>", tool_calls=None))
    assert llm.chat([]).tool_calls == []


def test_chat_handles_missing_usage():
    """Providers that omit usage numbers do not crash the wrapper."""
    llm, _ = _llm_returning(NS(content="hi", tool_calls=None), usage=None)
    assert llm.chat([]).usage.prompt_tokens == 0


def test_qwen3_local_disables_reasoning_for_speed():
    """The local qwen3 model is asked to skip slow chain-of-thought."""
    llm, seen = _llm_returning(NS(content="x", tool_calls=None))
    llm.chat([])
    assert seen["extra_body"] == {"reasoning_effort": "none"} and seen["temperature"] == 0.0
