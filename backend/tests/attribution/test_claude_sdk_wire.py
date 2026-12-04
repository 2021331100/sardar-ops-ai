"""The Claude adapter through the real ``anthropic`` SDK, with HTTP mocked (owner: Omi).

The other reasoning tests use a fake client, so they cannot see an SDK that rejects a
parameter: the adapter would turn that ``TypeError`` into "unavailable" and the demo would
quietly run on the rules fallback. Here the real client builds and parses every request.
No network, no key, no cost.
"""

from __future__ import annotations

import json

import anthropic
import httpx2 as httpx  # the SDK runs on httpx2; same API as httpx
import pytest

from sardar.adapters.reasoning.claude_adapter import ClaudeReasoning
from sardar.adapters.resilience import CircuitBreaker
from sardar.domain.agent.guardrails import check_output
from sardar.domain.agent.tasks import TASK_SCHEMAS

CONFIG = {
    "llm": {"models": {"heavy": "claude-sonnet-5-5", "light": "claude-haiku-5-5"}, "timeout_seconds": 5}
}
NARRATE = {
    "narrative": "Failures to ledger-service are pool_overflow after maxConnections went 200 -> 20.",
    "unknowns": [],
    "evidence": ["LOG-A1"],
}


def _message(text: str, *, model: str = "claude-sonnet-5-5", stop: str = "end_turn") -> dict:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 40},
    }


def _adapter(handler) -> tuple[ClaudeReasoning, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = anthropic.Anthropic(
        api_key="test-key", http_client=httpx.Client(transport=httpx.MockTransport(record)), max_retries=0
    )
    return ClaudeReasoning(CONFIG, client=client, breaker=CircuitBreaker("llm-test", 3, 60.0)), seen


def test_heavy_task_sends_a_valid_request_with_the_fallback_beta():
    adapter, seen = _adapter(lambda r: httpx.Response(200, json=_message(json.dumps(NARRATE))))
    r = adapter.complete("narrate", {"attribution": {}}, TASK_SCHEMAS["narrate"])

    assert r.error is None and r.parsed == NARRATE
    assert (r.tokens_in, r.tokens_out, r.model) == (120, 40, "claude-sonnet-5-5")
    assert check_output(r.raw_text, TASK_SCHEMAS["narrate"], {"LOG-A1"}.__contains__).accepted
    (req,) = seen
    body = json.loads(req.content)
    assert req.url.path == "/v1/messages"
    assert "server-side-fallback-2026-07-01" in req.headers["anthropic-beta"]
    assert body["model"] == "claude-sonnet-5-5" and body["fallbacks"] == "default"
    assert body["system"] and body["messages"][0]["role"] == "user"
    assert "<untrusted_data>" in body["system"]  # the system prompt says how to treat evidence text


def test_light_task_goes_to_the_plain_endpoint_without_beta_fields():
    adapter, seen = _adapter(lambda r: httpx.Response(200, json=_message("{}", model="claude-haiku-5-5")))
    adapter.complete("classify_log", {"line": "x"}, TASK_SCHEMAS["classify_log"])
    body = json.loads(seen[0].content)
    assert body["model"] == "claude-haiku-5-5" and "fallbacks" not in body
    assert "server-side-fallback" not in seen[0].headers.get("anthropic-beta", "")


def test_the_model_that_served_is_reported_when_the_fallback_answered():
    adapter, _ = _adapter(
        lambda r: httpx.Response(200, json=_message(json.dumps(NARRATE), model="claude-opus-5-5"))
    )
    assert adapter.complete("narrate", {}, TASK_SCHEMAS["narrate"]).model == "claude-opus-5-5"


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(200, json=_message("", stop="refusal")), "refusal"),
        (httpx.Response(200, json=_message("not json at all")), "malformed"),
        (
            httpx.Response(
                529, json={"type": "error", "error": {"type": "overloaded_error", "message": "x"}}
            ),
            "unavailable",
        ),
        (
            httpx.Response(
                401, json={"type": "error", "error": {"type": "authentication_error", "message": "x"}}
            ),
            "unavailable",
        ),
    ],
)
def test_api_outcomes_come_back_as_errors(response, error):
    adapter, _ = _adapter(lambda r: response)
    assert adapter.complete("narrate", {}, TASK_SCHEMAS["narrate"]).error == error
