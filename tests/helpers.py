"""Small test doubles shared by several test files."""
from commerceiq_ai.config import LLMConfig
from commerceiq_ai.llm import Completion, ToolCall, Usage


class FakeLLM:
    """A pretend language model that replays a scripted list of replies.

    This lets us test the whole agent (tools, guardrails, tracing) with no internet, no Ollama and
    no API key - and with 100% repeatable results, which a real LLM can never give.
    """

    def __init__(self, script):
        self.script = list(script)
        self.calls = []                      # every message list the agent sent us
        self.cfg = LLMConfig("fake", "http://fake", "fake-model", "x", "http://fake", "fake-embed")

    def chat(self, messages, tools=None, temperature=0.0, max_tokens=700):
        self.calls.append(messages)
        if not self.script:
            raise RuntimeError("FakeLLM script exhausted")
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def say(text):
    """A plain-text reply from the fake model."""
    return Completion(text, [], Usage(10, 5, 1, 0.01), "stop")


def call(name, **arguments):
    """The fake model asks to run a tool."""
    return Completion("", [ToolCall(f"id_{name}", name, arguments, "")], Usage(10, 5, 1, 0.01), "tool_calls")
