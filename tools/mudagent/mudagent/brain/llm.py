"""OpenAI-compatible HTTP LLM client with latency and token usage logging."""

from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .config import BackendConfig


@dataclass
class LLMReply:
    text: str
    latency_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""


class LLMClient:
    """Minimal stdlib OpenAI-compatible chat completions client."""

    def __init__(self, config: BackendConfig) -> None:
        self.config = config

    def _resolve_api_key(self) -> str:
        if self.config.api_key:
            return self.config.api_key
        if self.config.api_key_env:
            return os.environ.get(self.config.api_key_env, "")
        return ""

    def _post_sync(self, messages: list[dict[str, str]]) -> LLMReply:
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        headers = {"Content-Type": "application/json"}
        api_key = self._resolve_api_key()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        t0 = time.monotonic()
        with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        latency_ms = (time.monotonic() - t0) * 1000.0

        choices = body.get("choices") or []
        text = ""
        if choices:
            msg = choices[0].get("message") or {}
            text = (msg.get("content") or "").strip()

        usage = body.get("usage") or {}
        return LLMReply(
            text=text,
            latency_ms=round(latency_ms, 1),
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            model=body.get("model", self.config.model),
        )

    async def complete(self, messages: list[dict[str, str]]) -> LLMReply:
        return await asyncio.to_thread(self._post_sync, messages)
