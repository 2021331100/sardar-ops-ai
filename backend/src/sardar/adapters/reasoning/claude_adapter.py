"""Claude reasoning adapter (owner: Omi). The only module that imports the ``anthropic`` SDK.

The model only proposes. This adapter returns the raw text and a best-effort parse.
The caller always runs ``domain.agent.guardrails.check_output`` on the raw text, so a
malformed or out-of-policy answer is rejected by code, never trusted.

Failures never raise to the caller: they come back as ``ReasoningResult.error``
(``timeout``, ``breaker_open``, ``no_key``, ``unavailable``, ``refusal``, ``malformed``).
The fallback wrapper then switches to the rules adapter.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from sardar.adapters.resilience import BreakerOpen, CircuitBreaker
from sardar.adapters.resilience import breaker as shared_breaker
from sardar.domain.agent.tasks import build_prompt
from sardar.domain.types import ReasoningResult

LIGHT_TASKS = {"classify_log"}
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def extract_json(text: str) -> dict | None:
    """Parse the model's JSON object, tolerating a code fence around it."""
    body = _FENCE.sub("", text.strip()).strip()
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        start, end = body.find("{"), body.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(body[start : end + 1])
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


class ClaudeReasoning:
    def __init__(
        self, config: dict, client: Any | None = None, breaker: CircuitBreaker | None = None
    ) -> None:
        llm = config.get("llm", config)
        self.models = llm.get("models", {})
        self.timeout = float(llm.get("timeout_seconds", 30))
        self.max_tokens = int(llm.get("max_output_tokens", 16000))
        self.api_key_env = llm.get("api_key_env", "ANTHROPIC_API_KEY")
        # one shared breaker named "llm": its state shows on /ready and /platform/status
        self.breaker = breaker if breaker is not None else shared_breaker("llm", 3, 60.0)
        self._client = client

    def _model_for(self, task: str) -> str:
        key = "light" if task in LIGHT_TASKS else "heavy"
        return str(self.models.get(key, "claude-sonnet-5-5"))

    def _client_or_none(self) -> Any | None:
        if self._client is not None:
            return self._client
        if (
            not os.environ.get(self.api_key_env, "").strip()
            or os.environ.get(self.api_key_env) == "CHANGE_ME"
        ):
            return None
        import anthropic

        self._client = anthropic.Anthropic(timeout=self.timeout, max_retries=1)
        return self._client

    def _call(self, client: Any, model: str, system: str, user: str) -> Any:
        params: dict[str, Any] = {
            "model": model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        if model.startswith("claude-sonnet-5-5"):
            # on a policy decline, the API re-runs the request on a fallback model in the same call
            params["betas"] = ["server-side-fallback-2026-07-01"]
            params["fallbacks"] = "default"
            return client.beta.messages.create(**params)
        return client.messages.create(**params)

    def complete(self, task: str, payload: dict, schema: dict) -> ReasoningResult:
        model = self._model_for(task)
        client = self._client_or_none()
        if client is None:
            return ReasoningResult("", None, model, 0, 0, "no_key")
        system, user = build_prompt(task, payload)
        try:
            response = self.breaker.call(self._call, client, model, system, user)
        except BreakerOpen:
            return ReasoningResult("", None, model, 0, 0, "breaker_open")
        except Exception as exc:  # the SDK's typed errors, network errors: never raised to the caller
            name = type(exc).__name__
            return ReasoningResult("", None, model, 0, 0, "timeout" if "Timeout" in name else "unavailable")

        usage = getattr(response, "usage", None)
        tokens_in = int(getattr(usage, "input_tokens", 0) or 0)
        tokens_out = int(getattr(usage, "output_tokens", 0) or 0)
        served_by = str(getattr(response, "model", model) or model)
        if getattr(response, "stop_reason", None) == "refusal":
            return ReasoningResult("", None, served_by, tokens_in, tokens_out, "refusal")
        text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
        parsed = extract_json(text)
        error = None if parsed is not None else "malformed"
        if getattr(response, "stop_reason", None) == "max_tokens" and parsed is None:
            error = "malformed"
        return ReasoningResult(text, parsed, served_by, tokens_in, tokens_out, error)
