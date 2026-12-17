"""LLM providers behind one small interface. Selected with TURNSIGHT_LLM = mock | anthropic | openai | gemini | auto.

auto (default): anthropic if ANTHROPIC_API_KEY, else openai if OPENAI_API_KEY, else gemini if GEMINI_API_KEY /
GOOGLE_API_KEY, else mock. Model override: TURNSIGHT_MODEL. SDKs are imported lazily so the mock path needs none.

Conversation format (provider-neutral):
  {"role": "user", "content": str}
  {"role": "assistant", "text": str, "tool_calls": [ToolCall], "raw": <provider-native content>}
  {"role": "tool", "results": [{"call_id", "name", "content": str, "is_error": bool}]}
"""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from . import mock


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class LLMTurn:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None
    stop: str = "end_turn"  # end_turn | tool_use | refusal | max_tokens


class LLM(Protocol):
    name: str
    model: str

    def step(self, system: str, messages: list[dict], tools: list[dict], question: str, trace: list[dict]) -> LLMTurn: ...


# ----------------------------------------------------------------------------- mock
class MockLLM:
    """Rule-based planner/composer (see mock.py). Deterministic; no network."""

    name = "mock"
    model = "rule-based-v1"

    def step(self, system: str, messages: list[dict], tools: list[dict], question: str, trace: list[dict]) -> LLMTurn:
        if not trace:
            calls = mock.plan(question)
            if calls:
                return LLMTurn(tool_calls=[ToolCall(f"mock_{i}", n, a) for i, (n, a) in enumerate(calls)], stop="tool_use")
        return LLMTurn(text=mock.compose(question, trace))


# ----------------------------------------------------------------------------- Anthropic (official SDK)
class AnthropicLLM:
    name = "anthropic"

    def __init__(self, model: str | None = None) -> None:
        import anthropic  # lazy

        self.client = anthropic.Anthropic()  # ANTHROPIC_API_KEY or an `ant auth login` profile
        self.model = model or os.getenv("TURNSIGHT_MODEL", "claude-opus-5-5")

    def _messages(self, messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                # replay the provider-native content unchanged (keeps thinking / fallback blocks valid)
                out.append({"role": "assistant", "content": m["raw"] if m.get("raw") is not None else m["text"]})
            elif m["role"] == "tool":
                out.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": r["call_id"], "content": r["content"], "is_error": r["is_error"]}
                    for r in m["results"]]})
        return out

    def step(self, system: str, messages: list[dict], tools: list[dict], question: str, trace: list[dict]) -> LLMTurn:
        resp = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=system,
            messages=self._messages(messages),
            tools=[{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools],
            thinking={"type": "adaptive"},
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # server-side refusal fallback, routed by refusal category
        )
        if resp.stop_reason == "refusal":
            return LLMTurn(stop="refusal", raw=resp.content)
        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [ToolCall(b.id, b.name, dict(b.input)) for b in resp.content if b.type == "tool_use"]
        return LLMTurn(text=text, tool_calls=calls, raw=resp.content,
                       stop="tool_use" if calls else ("max_tokens" if resp.stop_reason == "max_tokens" else "end_turn"))


# ----------------------------------------------------------------------------- OpenAI (official SDK)
class OpenAILLM:
    name = "openai"

    def __init__(self, model: str | None = None) -> None:
        import openai  # lazy

        self.client = openai.OpenAI()
        self.model = model or os.getenv("TURNSIGHT_MODEL", "gpt-5")

    def step(self, system: str, messages: list[dict], tools: list[dict], question: str, trace: list[dict]) -> LLMTurn:
        conv: list[dict] = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "user":
                conv.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                msg: dict = {"role": "assistant", "content": m["text"] or None}
                if m["tool_calls"]:
                    msg["tool_calls"] = [{"id": c.id, "type": "function",
                                          "function": {"name": c.name, "arguments": json.dumps(c.args)}} for c in m["tool_calls"]]
                conv.append(msg)
            elif m["role"] == "tool":
                for r in m["results"]:
                    conv.append({"role": "tool", "tool_call_id": r["call_id"], "content": r["content"]})
        resp = self.client.chat.completions.create(
            model=self.model, messages=conv,
            tools=[{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                     "parameters": t["parameters"]}} for t in tools])
        ch = resp.choices[0]
        calls = []
        for c in ch.message.tool_calls or []:
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {"__invalid_json__": c.function.arguments}
            calls.append(ToolCall(c.id, c.function.name, args))
        return LLMTurn(text=ch.message.content or "", tool_calls=calls, raw=None,
                       stop="tool_use" if calls else "end_turn")


# ----------------------------------------------------------------------------- Gemini (google-genai SDK)
def _gemini_schema(s: Any) -> Any:
    """JSON Schema -> the OpenAPI subset Gemini accepts (nullable instead of anyOf-null, no additionalProperties)."""
    if isinstance(s, dict):
        if "anyOf" in s:
            opts = [o for o in s["anyOf"] if o.get("type") != "null"]
            base = _gemini_schema(opts[0]) if len(opts) == 1 else {"type": "string"}
            base = dict(base)
            base["nullable"] = True
            if "description" in s:
                base["description"] = s["description"]
            return base
        return {k: _gemini_schema(v) for k, v in s.items()
                if k not in ("additionalProperties", "default", "title", "exclusiveMinimum", "exclusiveMaximum")}
    if isinstance(s, list):
        return [_gemini_schema(v) for v in s]
    return s


class GeminiLLM:
    name = "gemini"

    def __init__(self, model: str | None = None) -> None:
        from google import genai  # lazy

        self.client = genai.Client()  # GEMINI_API_KEY / GOOGLE_API_KEY
        self.model = model or os.getenv("TURNSIGHT_MODEL", "gemini-2.5-flash")

    def step(self, system: str, messages: list[dict], tools: list[dict], question: str, trace: list[dict]) -> LLMTurn:
        from google.genai import types

        contents = []
        for m in messages:
            if m["role"] == "user":
                contents.append(types.Content(role="user", parts=[types.Part(text=m["content"])]))
            elif m["role"] == "assistant":
                if m.get("raw") is not None:
                    contents.append(m["raw"])
                else:
                    contents.append(types.Content(role="model", parts=[types.Part(text=m["text"] or "")]))
            elif m["role"] == "tool":
                contents.append(types.Content(role="user", parts=[
                    types.Part(function_response=types.FunctionResponse(name=r["name"], response={"result": r["content"]}))
                    for r in m["results"]]))
        decls = [types.FunctionDeclaration(name=t["name"], description=t["description"],
                                           parameters=_gemini_schema(t["parameters"])) for t in tools]
        resp = self.client.models.generate_content(
            model=self.model, contents=contents,
            config=types.GenerateContentConfig(system_instruction=system, tools=[types.Tool(function_declarations=decls)]))
        cand = resp.candidates[0].content
        calls, text = [], []
        for p in cand.parts or []:
            if getattr(p, "function_call", None):
                calls.append(ToolCall(p.function_call.id or f"g_{uuid.uuid4().hex[:8]}", p.function_call.name,
                                      dict(p.function_call.args or {})))
            elif getattr(p, "text", None):
                text.append(p.text)
        return LLMTurn(text="".join(text), tool_calls=calls, raw=cand, stop="tool_use" if calls else "end_turn")


# ----------------------------------------------------------------------------- factory
def get_llm(provider: str | None = None) -> LLM:
    p = (provider or os.getenv("TURNSIGHT_LLM", "auto")).lower()
    if p == "auto":
        if os.getenv("ANTHROPIC_API_KEY"):
            p = "anthropic"
        elif os.getenv("OPENAI_API_KEY"):
            p = "openai"
        elif os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
            p = "gemini"
        else:
            p = "mock"
    if p == "anthropic":
        return AnthropicLLM()
    if p == "openai":
        return OpenAILLM()
    if p == "gemini":
        return GeminiLLM()
    if p == "mock":
        return MockLLM()
    raise ValueError(f"unknown TURNSIGHT_LLM '{p}' (mock | anthropic | openai | gemini | auto)")
