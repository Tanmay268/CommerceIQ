"""Provider-agnostic configuration. Everything speaks the OpenAI-compatible chat API, so the same
code runs on a free local model (Ollama, default) or a hosted one (GitHub Models, Groq, Azure OpenAI)
by changing environment variables only - no code changes, no paid API required.

    AI_PROVIDER = ollama (default) | github | groq | azure | custom
    LLM_MODEL / LLM_BASE_URL / LLM_API_KEY override the preset.
    AI_DATABASE_URL  optional dedicated *read-only* DB role for the agent (falls back to DATABASE_URL / POSTGRES_*).
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")  # never overrides variables already set in the environment

PRESETS = {
    "ollama": dict(base_url="http://localhost:11434/v1", model="qwen3:8b", key_env=None, key="ollama"),
    "github": dict(base_url="https://models.github.ai/inference", model="openai/gpt-4o-mini", key_env="GITHUB_TOKEN"),
    "groq":   dict(base_url="https://api.groq.com/openai/v1", model="llama-3.3-70b-versatile", key_env="GROQ_API_KEY"),
    "azure":  dict(base_url=None, model=None, key_env="AZURE_OPENAI_API_KEY"),  # endpoint + deployment from env
}


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    base_url: str
    model: str
    api_key: str
    embed_base_url: str
    embed_model: str
    timeout: float = 300.0

    @property
    def is_local(self) -> bool:
        return self.provider == "ollama"


def load_llm_config(provider: str | None = None, model: str | None = None) -> LLMConfig:
    provider = (provider or os.getenv("AI_PROVIDER", "ollama")).lower()
    preset = PRESETS.get(provider, {})
    base_url = os.getenv("LLM_BASE_URL") or preset.get("base_url")
    mdl = model or os.getenv("LLM_MODEL") or preset.get("model")
    if provider == "azure":
        endpoint = os.getenv("AZURE_OPENAI_ENDPOINT", "").rstrip("/")
        base_url = base_url or (endpoint + "/openai/v1/" if endpoint else None)
        mdl = mdl or os.getenv("AZURE_OPENAI_DEPLOYMENT")
    key = os.getenv("LLM_API_KEY") or (os.getenv(preset["key_env"]) if preset.get("key_env") else None) or preset.get("key")
    if not (base_url and mdl and key):
        raise RuntimeError(f"LLM provider '{provider}' is not fully configured (need base_url, model, api key). See commerceiq_ai/config.py.")
    return LLMConfig(
        provider=provider, base_url=base_url, model=mdl, api_key=key,
        # embeddings default to the free local Ollama model regardless of the chat provider
        embed_base_url=os.getenv("EMBED_BASE_URL", "http://localhost:11434/v1"),
        embed_model=os.getenv("EMBED_MODEL", "nomic-embed-text"),
    )


def database_url() -> str:
    """URL the AI layer queries. Prefer a dedicated read-only role via AI_DATABASE_URL."""
    for key in ("AI_DATABASE_URL", "DATABASE_URL", "POSTGRES_URL"):
        if os.getenv(key):
            return os.environ[key]
    e = os.environ  # same POSTGRES_* convention as src/db.py, without importing Streamlit
    return (f"postgresql+psycopg2://{e['POSTGRES_USER']}:{e['POSTGRES_PASSWORD']}@{e.get('POSTGRES_HOST', 'localhost')}"
            f":{e.get('POSTGRES_PORT', '5432')}/{e['POSTGRES_DB']}")
