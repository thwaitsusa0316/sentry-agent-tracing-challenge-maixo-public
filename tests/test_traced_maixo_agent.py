"""Tests for the maiXo Sentry Agent Tracing Challenge harness."""
from src.traced_maixo_agent import run_traced_agent


def test_broken_vs_fixed_trace_metrics() -> None:
    broken = run_traced_agent(mode="broken", dsn="")
    fixed = run_traced_agent(mode="fixed", dsn="")

    assert broken.status == "recovered_after_retries"
    assert broken.failed_tool_calls == 3
    assert broken.model_calls == 4

    assert fixed.status == "passed_first_try"
    assert fixed.failed_tool_calls == 0
    assert fixed.model_calls == 1
    assert fixed.total_tokens < broken.total_tokens
    assert fixed.duration_ms < broken.duration_ms
