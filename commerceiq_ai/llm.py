"""Thin OpenAI-compatible client wrapper: tool calling, token/latency accounting, embeddings."""

import json
import re
import time
from dataclasses import dataclass, field

from openai import OpenAI

from .config import LLMConfig, load_llm_config


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_calls: int = 0
    llm_seconds: float = 0.0

    def add(self, other: "Usage"):
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.llm_calls += other.llm_calls
        self.llm_seconds += other.llm_seconds


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    raw_arguments: str = ""


@dataclass
class Completion:
    content: str
    tool_calls: list = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    finish_reason: str = ""


_THINK = re.compile(r"<think>.*?</think>", re.S)
# some small models emit tool calls as text: <tool_call>{"name":..,"arguments":{..}}</tool_call>
_TEXT_TOOL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)


def _parse_args(s) -> dict:
    if isinstance(s, dict):
        return s
    try:
        v = json.loads(s or "{}")
        return v if isinstance(v, dict) else {}
    except json.JSONDecodeError:
        return {}


class LLM:
    def __init__(self, cfg: LLMConfig | None = None):
        self.cfg = cfg or load_llm_config()
        self.client = OpenAI(base_url=self.cfg.base_url, api_key=self.cfg.api_key, timeout=self.cfg.timeout, max_retries=1)
        self._embed_client = None

    def chat(self, messages: list, tools: list | None = None, temperature: float = 0.0, max_tokens: int = 700) -> Completion:
        kwargs = dict(model=self.cfg.model, messages=messages, temperature=temperature, max_tokens=max_tokens)
        if tools:
            kwargs["tools"] = tools
        if self.cfg.is_local and self.cfg.model.startswith("qwen3"):
            kwargs["extra_body"] = {"reasoning_effort": "none"}  # skip slow chain-of-thought on CPU
        t0 = time.perf_counter()
        resp = self.client.chat.completions.create(**kwargs)
        dt = time.perf_counter() - t0
        msg = resp.choices[0].message
        content = _THINK.sub("", msg.content or "").strip()
        calls = [ToolCall(tc.id, tc.function.name, _parse_args(tc.function.arguments), tc.function.arguments or "")
                 for tc in (msg.tool_calls or [])]
        if not calls:  # fallback for models that print the call as text
            for i, m in enumerate(_TEXT_TOOL.finditer(content)):
                try:
                    d = json.loads(m.group(1))
                    calls.append(ToolCall(f"text_{i}", d.get("name", ""), _parse_args(d.get("arguments", {}))))
                except json.JSONDecodeError:
                    pass
            if calls:
                content = _TEXT_TOOL.sub("", content).strip()
        u = resp.usage
        usage = Usage(getattr(u, "prompt_tokens", 0) or 0, getattr(u, "completion_tokens", 0) or 0, 1, dt)
        return Completion(content, calls, usage, resp.choices[0].finish_reason or "")

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self._embed_client is None:
            self._embed_client = OpenAI(base_url=self.cfg.embed_base_url, api_key="x", timeout=120, max_retries=1)
        out = []
        for i in range(0, len(texts), 16):
            r = self._embed_client.embeddings.create(model=self.cfg.embed_model, input=texts[i:i + 16])
            out.extend(d.embedding for d in r.data)
        return out
