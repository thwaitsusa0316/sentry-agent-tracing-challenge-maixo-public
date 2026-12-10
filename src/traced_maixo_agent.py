"""Public-safe maiXo Agent Tracing harness for the Sentry Agent Tracing Challenge.

Instruments agent runs, LLM calls, tool calls, token usage, and conversation IDs
using Sentry Agent Tracing (`gen_ai.*` span attributes). Supports both `--mode broken`
(reproducing a broken tool call + token-wasting retry loop) and `--mode fixed`
(schema-validated tool call + bounded retries + deduplicated context).
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import sentry_sdk
    from sentry_sdk.ai.utils import set_conversation_id
    from sentry_sdk.consts import OP, SPANDATA
except ImportError:  # pragma: no cover
    sentry_sdk = None  # type: ignore[assignment]
    set_conversation_id = None  # type: ignore[assignment,misc]
    OP = None  # type: ignore[assignment,misc]
    SPANDATA = None  # type: ignore[assignment,misc]

AGENT_NAME = "maixo_builder_agent"
VERIFIER_AGENT_NAME = "maixo_verifier_agent"
MODEL_NAME = "maixo-builder-demo"
GEN_AI_SYSTEM = "maixo-demo"
SPAN_ORIGIN = "auto.ai.maixo_sentry_challenge"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_OLLAMA_MODEL = "qwen2.5-coder:7b-instruct"
TOOL_DEFINITIONS = [
    {
        "name": "run_code_check",
        "description": "Validate target_path and run lint and unit checks.",
    }
]


@dataclass
class TraceRunSummary:
    mode: str
    conversation_id: str
    sentry_enabled: bool
    model_calls: int
    tool_calls: int
    failed_tool_calls: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    duration_ms: float
    status: str
    backend: str = "simulated"
    model: str = MODEL_NAME
    handoffs: int = 0


def _call_ollama_chat(
    model: str,
    prompt_text: str,
    *,
    system_prompt: str,
    max_tokens: int = 96,
    ollama_url: str = DEFAULT_OLLAMA_URL,
) -> Tuple[str, int, int]:
    """Execute a real local open-weight model call via Ollama and return (text, in_tok, out_tok)."""
    payload = {
        "model": model,
        "stream": False,
        "keep_alive": "5m",
        "options": {"temperature": 0.1, "num_predict": max_tokens},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt_text},
        ],
    }
    req = urllib.request.Request(
        ollama_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    content = str((body.get("message") or {}).get("content") or "").strip()
    in_tok = int(body.get("prompt_eval_count") or max(1, len(prompt_text) // 4))
    out_tok = int(body.get("eval_count") or max(1, len(content) // 4))
    return content, in_tok, out_tok


def load_local_env() -> None:
    """Load key=value pairs from repo-root `.env` when present (no extra dependency)."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, _, val = s.partition("=")
        key, val = key.strip(), val.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = val


def init_sentry(dsn: Optional[str] = None, *, transport: Optional[Any] = None) -> bool:
    """Initialize Sentry Agent Tracing when a DSN is available."""
    if sentry_sdk is None or OP is None:
        return False
    resolved_dsn = (dsn if dsn is not None else os.environ.get("SENTRY_DSN", "")).strip()
    if not resolved_dsn:
        return False
    if sentry_sdk.is_initialized():
        sentry_sdk.get_client().close()
    kwargs: Dict[str, Any] = {
        "dsn": resolved_dsn,
        "traces_sample_rate": 1.0,
        "environment": os.environ.get("SENTRY_ENV", "dev-challenge"),
        "release": "maixo-sentry-challenge@0.2.0",
        "data_collection": {"gen_ai": {"inputs": True, "outputs": True}},
        "_experiments": {"agent_setup_complete": True},
    }
    if transport is not None:
        kwargs["transport"] = transport
    sentry_sdk.init(**kwargs)
    return True


def _chat_span(
    name: str,
    conv_id: str,
    *,
    model_name: str,
    provider_name: str,
    prompt_text: str,
    tool_call_id: str,
    tool_payload: Dict[str, Any],
) -> Any:
    assert sentry_sdk is not None and OP is not None and SPANDATA is not None
    input_messages = [{"role": "user", "parts": [{"type": "text", "content": prompt_text}]}]
    return sentry_sdk.start_span(
        name=name,
        attributes={
            "sentry.op": OP.GEN_AI_CHAT,
            "sentry.origin": SPAN_ORIGIN,
            SPANDATA.GEN_AI_OPERATION_NAME: "chat",
            SPANDATA.GEN_AI_PROVIDER_NAME: provider_name,
            SPANDATA.GEN_AI_SYSTEM: provider_name,
            SPANDATA.GEN_AI_AGENT_NAME: AGENT_NAME,
            SPANDATA.GEN_AI_REQUEST_MODEL: model_name,
            SPANDATA.GEN_AI_RESPONSE_MODEL: model_name,
            SPANDATA.GEN_AI_TOOL_DEFINITIONS: json.dumps(TOOL_DEFINITIONS),
            SPANDATA.GEN_AI_INPUT_MESSAGES: json.dumps(input_messages),
            SPANDATA.GEN_AI_RESPONSE_FINISH_REASONS: json.dumps(["tool_calls"]),
            SPANDATA.GEN_AI_CONVERSATION_ID: conv_id,
        },
    )


def _tool_span(tool_name: str, tool_input: Dict[str, Any], conv_id: str) -> Any:
    assert sentry_sdk is not None and OP is not None and SPANDATA is not None
    args_json = json.dumps(tool_input)
    return sentry_sdk.start_span(
        name=f"execute_tool {tool_name}",
        attributes={
            "sentry.op": OP.GEN_AI_EXECUTE_TOOL,
            "sentry.origin": SPAN_ORIGIN,
            SPANDATA.GEN_AI_OPERATION_NAME: "execute_tool",
            SPANDATA.GEN_AI_AGENT_NAME: AGENT_NAME,
            SPANDATA.GEN_AI_TOOL_NAME: tool_name,
            SPANDATA.GEN_AI_TOOL_DESCRIPTION: TOOL_DEFINITIONS[0]["description"],
            SPANDATA.GEN_AI_TOOL_CALL_ARGUMENTS: args_json,
            SPANDATA.GEN_AI_CONVERSATION_ID: conv_id,
        },
    )


def _handoff_span(
    from_agent: str,
    to_agent: str,
    conv_id: str,
    *,
    reason: str,
    context_chars: int,
) -> Any:
    assert sentry_sdk is not None and OP is not None and SPANDATA is not None
    return sentry_sdk.start_span(
        name=f"handoff {from_agent} -> {to_agent}",
        attributes={
            "sentry.op": OP.GEN_AI_HANDOFF,
            "sentry.origin": SPAN_ORIGIN,
            SPANDATA.GEN_AI_OPERATION_NAME: "handoff",
            SPANDATA.GEN_AI_AGENT_NAME: from_agent,
            SPANDATA.GEN_AI_CONVERSATION_ID: conv_id,
            "maixo.handoff.from": from_agent,
            "maixo.handoff.to": to_agent,
            "maixo.handoff.reason": reason,
            "maixo.handoff.context_chars": context_chars,
        },
    )


def _execute_code_check_tool(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic verification tool that requires `target_path` (str) and `checks` (list)."""
    if "target_path" not in payload or not isinstance(payload.get("checks"), list):
        raise ValueError("Invalid tool payload: 'target_path' (str) and 'checks' (list) are required.")
    return {"ok": True, "checked": payload["target_path"], "passed": len(payload["checks"])}


def run_traced_agent(
    mode: str = "fixed",
    *,
    conversation_id: Optional[str] = None,
    dsn: Optional[str] = None,
    transport: Optional[Any] = None,
    backend: str = "simulated",
    model: Optional[str] = None,
    ollama_url: str = DEFAULT_OLLAMA_URL,
) -> TraceRunSummary:
    """Execute one traced two-agent (Builder <-> Verifier) run in 'broken' or 'fixed' mode."""
    load_local_env()
    if mode not in ("broken", "fixed"):
        raise ValueError("mode must be 'broken' or 'fixed'")
    if backend not in ("simulated", "ollama"):
        raise ValueError("backend must be 'simulated' or 'ollama'")

    resolved_model = model or (DEFAULT_OLLAMA_MODEL if backend == "ollama" else MODEL_NAME)
    provider_name = "ollama" if backend == "ollama" else GEN_AI_SYSTEM
    conv_id = conversation_id or f"maixo-conv-{uuid.uuid4().hex[:8]}"
    sentry_on = init_sentry(dsn=dsn, transport=transport)
    t0 = time.perf_counter()

    model_calls = 0
    tool_calls = 0
    failed_tool_calls = 0
    handoffs = 0
    input_tokens = 0
    output_tokens = 0

    if sentry_on and sentry_sdk is not None:
        sentry_sdk.set_user({"id": "maixo-demo-user", "username": "maixo-verify-demo"})
    if sentry_on and set_conversation_id is not None:
        set_conversation_id(conv_id)

    def _run_model_step(
        span_name: str,
        prompt_text: str,
        tool_call_id: str,
        tool_payload: Dict[str, Any],
        sim_in_tok: int,
        sim_out_tok: int,
        sim_sleep_s: float,
    ) -> Tuple[int, int, str]:
        if sentry_on and sentry_sdk is not None:
            with _chat_span(
                span_name,
                conv_id,
                model_name=resolved_model,
                provider_name=provider_name,
                prompt_text=prompt_text,
                tool_call_id=tool_call_id,
                tool_payload=tool_payload,
            ) as csp:
                if backend == "ollama":
                    reply_text, in_tok, out_tok = _call_ollama_chat(
                        resolved_model,
                        prompt_text,
                        system_prompt="You are a concise coding verification agent. Respond in one short sentence explaining the tool call.",
                        max_tokens=64,
                        ollama_url=ollama_url,
                    )
                else:
                    time.sleep(sim_sleep_s)
                    reply_text = f"Calling run_code_check with {json.dumps(tool_payload)}"
                    in_tok, out_tok = sim_in_tok, sim_out_tok
                csp.set_attribute(SPANDATA.GEN_AI_USAGE_INPUT_TOKENS, in_tok)
                csp.set_attribute(SPANDATA.GEN_AI_USAGE_OUTPUT_TOKENS, out_tok)
                csp.set_attribute(SPANDATA.GEN_AI_USAGE_TOTAL_TOKENS, in_tok + out_tok)
                csp.set_attribute(
                    SPANDATA.GEN_AI_OUTPUT_MESSAGES,
                    json.dumps(
                        [
                            {
                                "role": "assistant",
                                "parts": [
                                    {"type": "text", "content": reply_text},
                                    {
                                        "type": "tool_call",
                                        "id": tool_call_id,
                                        "name": "run_code_check",
                                        "arguments": tool_payload,
                                    },
                                ],
                            }
                        ]
                    ),
                )
                return in_tok, out_tok, reply_text

        if backend == "ollama":
            reply_text, in_tok, out_tok = _call_ollama_chat(
                resolved_model,
                prompt_text,
                system_prompt="You are a concise coding verification agent. Respond in one short sentence explaining the tool call.",
                max_tokens=64,
                ollama_url=ollama_url,
            )
            return in_tok, out_tok, reply_text
        return sim_in_tok, sim_out_tok, f"Calling run_code_check with {json.dumps(tool_payload)}"

    def _run_body() -> str:
        nonlocal model_calls, tool_calls, failed_tool_calls, handoffs, input_tokens, output_tokens
        if mode == "broken":
            attempts = 4
            accumulated_history: List[str] = []
            for attempt in range(1, attempts + 1):
                model_calls += 1
                bad_payload: Dict[str, Any] = (
                    {"path": "src/service.py"}
                    if attempt < attempts
                    else {"target_path": "src/service.py", "checks": ["lint", "unit"]}
                )
                # Broken behavior: resend growing unpruned retry/verifier transcript on every attempt
                bloated_history = "\n".join(accumulated_history)
                prompt_text = (
                    f"Attempt {attempt}: verify src/service.py with lint and unit checks.\n"
                    f"Prior Builder<->Verifier transcript:\n{bloated_history}"
                    if bloated_history
                    else "Attempt 1: verify src/service.py with lint and unit checks."
                )
                in_tok, out_tok, reply_text = _run_model_step(
                    f"chat {resolved_model}",
                    prompt_text,
                    f"call_broken_{attempt}",
                    bad_payload,
                    sim_in_tok=1850 * attempt,
                    sim_out_tok=420,
                    sim_sleep_s=0.005,
                )
                input_tokens += in_tok
                output_tokens += out_tok
                tool_calls += 1
                try:
                    if sentry_on and sentry_sdk is not None:
                        with _tool_span("run_code_check", bad_payload, conv_id) as tsp:
                            tsp.set_attribute(SPANDATA.GEN_AI_TOOL_INPUT, json.dumps(bad_payload))
                            try:
                                res = _execute_code_check_tool(bad_payload)
                                res_json = json.dumps(res)
                                tsp.set_attribute(SPANDATA.GEN_AI_TOOL_CALL_RESULT, res_json)
                                tsp.set_attribute(SPANDATA.GEN_AI_TOOL_OUTPUT, res_json)
                            except ValueError as exc:
                                failed_tool_calls += 1
                                tsp.status = "error"
                                tsp.set_attribute("error.type", type(exc).__name__)
                                tsp.set_attribute("sentry.status.message", repr(exc))
                                if attempt == 1:
                                    sentry_sdk.capture_exception(exc)
                                time.sleep(0.02)
                                # Runaway ping-pong handoff back to Verifier and Builder with growing error history
                                handoffs += 1
                                dump_entry = (
                                    f"[Turn {attempt}] Builder reply: {reply_text} | "
                                    f"Tool payload={json.dumps(bad_payload)} | Error={exc} | "
                                    f"Verifier rejected and bounced full log back to Builder. "
                                    + ("retry_context_padding " * 80)
                                )
                                accumulated_history.append(dump_entry)
                                with _handoff_span(
                                    AGENT_NAME,
                                    VERIFIER_AGENT_NAME,
                                    conv_id,
                                    reason="tool_error_bounce_retry",
                                    context_chars=sum(len(x) for x in accumulated_history),
                                ):
                                    time.sleep(0.005)
                    else:
                        _execute_code_check_tool(bad_payload)
                except ValueError as exc:
                    failed_tool_calls += 1
                    handoffs += 1
                    accumulated_history.append(f"[Turn {attempt}] Error={exc}")
                    time.sleep(0.02)
            return "recovered_after_retries"

        # Fixed mode: pre-call schema validation + deduplicated compact context + single clean handoff
        model_calls += 1
        valid_payload = {"target_path": "src/service.py", "checks": ["lint", "unit"]}
        in_tok, out_tok, _ = _run_model_step(
            f"chat {resolved_model}",
            "Verify src/service.py using validated run_code_check schema (target_path + checks).",
            "call_fixed_1",
            valid_payload,
            sim_in_tok=620,
            sim_out_tok=190,
            sim_sleep_s=0.002,
        )
        input_tokens += in_tok
        output_tokens += out_tok
        tool_calls += 1
        if sentry_on and sentry_sdk is not None:
            with _tool_span("run_code_check", valid_payload, conv_id) as tsp:
                tsp.set_attribute(SPANDATA.GEN_AI_TOOL_INPUT, json.dumps(valid_payload))
                res = _execute_code_check_tool(valid_payload)
                res_json = json.dumps(res)
                tsp.set_attribute(SPANDATA.GEN_AI_TOOL_CALL_RESULT, res_json)
                tsp.set_attribute(SPANDATA.GEN_AI_TOOL_OUTPUT, res_json)
            handoffs += 1
            with _handoff_span(
                AGENT_NAME,
                VERIFIER_AGENT_NAME,
                conv_id,
                reason="validated_single_pass_signoff",
                context_chars=len(res_json),
            ):
                pass
        else:
            _execute_code_check_tool(valid_payload)
            handoffs += 1
        return "passed_first_try"

    if sentry_on and sentry_sdk is not None and OP is not None and SPANDATA is not None:
        sentry_sdk.new_trace()
        agent_input = [
            {
                "role": "user",
                "parts": [
                    {
                        "type": "text",
                        "content": f"Run maiXo two-agent build-and-verify workflow on src/service.py ({mode} mode, {backend} backend).",
                    }
                ],
            }
        ]
        with sentry_sdk.start_span(
            name=f"invoke_agent {AGENT_NAME}:{mode}",
            attributes={
                "sentry.op": OP.GEN_AI_INVOKE_AGENT,
                "sentry.origin": SPAN_ORIGIN,
                SPANDATA.GEN_AI_OPERATION_NAME: "invoke_agent",
                SPANDATA.GEN_AI_AGENT_NAME: AGENT_NAME,
                SPANDATA.GEN_AI_PIPELINE_NAME: "maixo-two-agent-verify",
                SPANDATA.GEN_AI_TOOL_DEFINITIONS: json.dumps(TOOL_DEFINITIONS),
                SPANDATA.GEN_AI_INPUT_MESSAGES: json.dumps(agent_input),
                SPANDATA.GEN_AI_CONVERSATION_ID: conv_id,
                "maixo.mode": mode,
                "maixo.backend": backend,
                "maixo.model": resolved_model,
            },
        ) as tx:
            status = _run_body()
            tx.set_attribute(
                SPANDATA.GEN_AI_OUTPUT_MESSAGES,
                json.dumps(
                    [
                        {
                            "role": "assistant",
                            "parts": [
                                {
                                    "type": "text",
                                    "content": f"Two-agent workflow finished ({status}): {model_calls} model call(s), {failed_tool_calls} failed tool call(s), {handoffs} handoff(s), {input_tokens + output_tokens} total tokens.",
                                }
                            ],
                        }
                    ]
                ),
            )
            tx.set_attribute(SPANDATA.GEN_AI_USAGE_INPUT_TOKENS, input_tokens)
            tx.set_attribute(SPANDATA.GEN_AI_USAGE_OUTPUT_TOKENS, output_tokens)
            tx.set_attribute(SPANDATA.GEN_AI_USAGE_TOTAL_TOKENS, input_tokens + output_tokens)
            tx.set_attribute("maixo.failed_tool_calls", failed_tool_calls)
            tx.set_attribute("maixo.handoffs", handoffs)
        sentry_sdk.flush(timeout=5.0)
        if transport is None:
            sentry_sdk.get_client().close(timeout=5.0)
    else:
        status = _run_body()

    duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return TraceRunSummary(
        mode=mode,
        conversation_id=conv_id,
        sentry_enabled=sentry_on,
        model_calls=model_calls,
        tool_calls=tool_calls,
        failed_tool_calls=failed_tool_calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        duration_ms=duration_ms,
        status=status,
        backend=backend,
        model=resolved_model,
        handoffs=handoffs,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run maiXo Sentry Agent Tracing demo.")
    parser.add_argument("--mode", choices=["broken", "fixed"], default="fixed")
    parser.add_argument("--backend", choices=["simulated", "ollama"], default="simulated")
    parser.add_argument("--model", default=None, help="Override model name (e.g. qwen2.5-coder:7b-instruct)")
    args = parser.parse_args()
    summary = run_traced_agent(mode=args.mode, backend=args.backend, model=args.model)
    print(json.dumps(asdict(summary), indent=2))


if __name__ == "__main__":
    main()