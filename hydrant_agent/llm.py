"""Local model client. Ollama exposes an OpenAI-compatible API, so the openai package is used.

Configure with environment variables:
  HFA_BASE_URL  (default http://localhost:11434/v1)
  HFA_MODEL     (default qwen2.5:7b)
"""

from __future__ import annotations

import os
import time

from openai import OpenAI

BASE_URL = os.environ.get("HFA_BASE_URL", "http://localhost:11434/v1")
MODEL = os.environ.get("HFA_MODEL", "qwen2.5:7b")


def client() -> OpenAI:
    # Fail fast on a hung call (laptop sleep, model unloaded) instead of waiting out long retries;
    # the guard and escalation rules handle a failed extraction safely.
    timeout = float(os.environ.get("HFA_TIMEOUT_S", "180"))
    return OpenAI(base_url=BASE_URL, api_key=os.environ.get("HFA_API_KEY", "ollama"), timeout=timeout, max_retries=1)


def chat(messages: list[dict], *, model: str | None = None, json_mode: bool = False,
         tools: list[dict] | None = None, temperature: float = 0.0):
    """One chat call. Returns (message, seconds)."""
    kwargs = {"model": model or MODEL, "messages": messages, "temperature": temperature}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if tools:
        kwargs["tools"] = tools
    t0 = time.perf_counter()
    resp = client().chat.completions.create(**kwargs)
    return resp.choices[0].message, time.perf_counter() - t0


def available(model: str | None = None) -> bool:
    try:
        names = [m.id for m in client().models.list().data]
        return (model or MODEL) in names
    except Exception:
        return False
