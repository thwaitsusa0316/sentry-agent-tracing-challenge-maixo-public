"""Verify Sentry Agent Tracing envelope shape (offline transport capture)."""
from __future__ import annotations

import json
from typing import Any, List

import pytest
import sentry_sdk
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from src.traced_maixo_agent import run_traced_agent


class _CaptureTransport(Transport):
    def __init__(self) -> None:
        super().__init__(options={"dsn": "https://public@o4500000000000000.ingest.us.sentry.io/0"})
        self.envelopes: List[Envelope] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.envelopes.append(envelope)


def _spans_from_envelopes(envelopes: List[Envelope]) -> List[dict[str, Any]]:
    spans: List[dict[str, Any]] = []
    for env in envelopes:
        for item in env.items:
            if item.type != "span":
                continue
            payload = json.loads(item.get_bytes().decode("utf-8"))
            items: List[dict[str, Any]]
            if isinstance(payload.get("items"), list):
                items = payload["items"]
            else:
                items = [payload]
            spans.extend(items)
    return spans


def _attr_value(attrs: dict[str, Any], key: str) -> Any:
    raw = attrs.get(key)
    if isinstance(raw, dict) and "value" in raw:
        return raw["value"]
    return raw


def _span_ops_from_envelopes(envelopes: List[Envelope]) -> List[str]:
    ops: List[str] = []
    for span in _spans_from_envelopes(envelopes):
        attrs = span.get("attributes") or {}
        val = _attr_value(attrs, "sentry.op")
        if val is not None:
            ops.append(str(val))
    return ops


@pytest.fixture(autouse=True)
def _reset_sentry_client() -> None:
    """Prevent SDK singleton leakage between tests."""
    if sentry_sdk.is_initialized():
        sentry_sdk.get_client().close()
    yield
    if sentry_sdk.is_initialized():
        sentry_sdk.get_client().close()


def test_fixed_mode_emits_gen_ai_span_ops() -> None:
    transport = _CaptureTransport()
    summary = run_traced_agent(
        mode="fixed",
        dsn="https://public@o4500000000000000.ingest.us.sentry.io/0",
        transport=transport,
        conversation_id="test-conv-fixed",
    )
    assert summary.sentry_enabled is True
    assert summary.handoffs == 1
    spans = _spans_from_envelopes(transport.envelopes)
    ops = _span_ops_from_envelopes(transport.envelopes)
    assert "gen_ai.invoke_agent" in ops
    assert "gen_ai.chat" in ops
    assert "gen_ai.execute_tool" in ops
    assert "gen_ai.handoff" in ops
    for span in spans:
        attrs = span.get("attributes") or {}
        assert _attr_value(attrs, "gen_ai.conversation.id") == "test-conv-fixed"
        assert _attr_value(attrs, "gen_ai.agent.name") == "maixo_builder_agent"
    tool_spans = [s for s in spans if _attr_value(s.get("attributes") or {}, "sentry.op") == "gen_ai.execute_tool"]
    assert len(tool_spans) == 1
    assert "target_path" in str(_attr_value(tool_spans[0].get("attributes") or {}, "gen_ai.tool.call.arguments"))


def test_broken_mode_enables_sentry_and_records_failures() -> None:
    transport = _CaptureTransport()
    summary = run_traced_agent(
        mode="broken",
        dsn="https://public@o4500000000000000.ingest.us.sentry.io/0",
        transport=transport,
        conversation_id="test-conv-broken",
    )
    assert summary.sentry_enabled is True
    assert summary.failed_tool_calls == 3
    assert summary.handoffs == 3
    spans = _spans_from_envelopes(transport.envelopes)
    ops = _span_ops_from_envelopes(transport.envelopes)
    assert ops.count("gen_ai.execute_tool") == 4
    assert ops.count("gen_ai.chat") == 4
    assert ops.count("gen_ai.handoff") == 3
    assert "gen_ai.invoke_agent" in ops
    error_tools = [
        s
        for s in spans
        if _attr_value(s.get("attributes") or {}, "sentry.op") == "gen_ai.execute_tool"
        and _attr_value(s.get("attributes") or {}, "error.type") == "ValueError"
    ]
    assert len(error_tools) == 3