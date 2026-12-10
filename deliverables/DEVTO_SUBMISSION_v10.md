---
title: "635 Million Tokens Burned Untraced — How Sentry Agent Tracing Exposes & Fixes Runaway Agent Loops"
published: false
description: "An untraced runaway multi-agent loop burned 635.1M tokens and fired 12,390 failed calls in under 10 hours. Here is how we reproduced the retry-and-snowball pattern on a local open-weight model with Sentry Agent Tracing (AI Spans, Handoffs, Tool Errors, Conversations) and cut per-run tokens by 96.3%."
tags: sentrychallenge, ai, observability, python
cover_image: https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/slides/v8_01_split_summary.png
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/devteam/join-the-sentry-agent-tracing-challenge-3000-in-prizes-across-three-winners-45a4).*

## At a Glance — Motivation vs. Controlled Proof

*Based on a real event using a Claude harness.*

![Without Sentry vs With Sentry](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/slides/v8_01_split_summary.png)

- **Watch the 2-Minute Comparative HD Video Demo (v8 — with live Sentry screens):** [Download / Play `maixo_sentry_demo_v8.mp4` (1080p, synced captions)](https://github.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/releases/download/v8/maixo_sentry_demo_v8.mp4) ([Release Page](https://github.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/releases/tag/v8))
- **Public Reproducible Repository:** [thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public](https://github.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public)

## Act 1 — The Real Untraced Incident (Why We Built This)

A few months ago, our automated build-and-verify pipeline hit a silent runaway failure across two connected subscriptions (**SuperGrok** and **Cursor**). Because the pipeline had **no live agent tracing** measuring per-turn token growth, tool errors, or agent handoffs, the storm stayed invisible in flat logs until both accounts hit zero:

| Historical Untraced Incident Metric | Verified Incident Total | What Went Wrong |
| :--- | :---: | :--- |
| **Tokens Burned** | **635.1M tokens** (`635,094,295`) | **91%** were repeated context re-reads (~7 hrs active burn, `< 10 hrs` wall time) |
| **Failed Retry Calls** | **12,390 failed calls** | `11,115` Grok `402 Payment Required` retries + `1,275` Cursor failed calls |
| **Accounts Drained** | **2 full subscriptions** | SuperGrok + Cursor exhausted in a single morning |
| **Worst Single Session** | **9.82M tokens** | `76` model calls and `179` tool calls inside one runaway session |

*Note: This historical incident was completely untraced and involved HTTP `402` quota retries plus context re-reads. To prove how Sentry Agent Tracing diagnoses and prevents runaway loops in practice, we built a separate, controlled local reproduction below.*

## Act 2 — Controlled Local Reproduction with Sentry Python SDK 3.0.2

We built a clean, public-safe two-agent **Builder ↔ Verifier** harness ([`src/traced_maixo_agent.py`](https://github.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/blob/main/src/traced_maixo_agent.py)) running on a **real local open-weight model (`qwen2.5-coder:7b-instruct` via Ollama, $0 API cost)** and instrumented it with **Sentry Python SDK 3.0.2**:

```python
import sentry_sdk
from sentry_sdk.ai.monitoring import set_conversation_id
from sentry_sdk.consts import OP, SPANDATA

set_conversation_id(conv_id)  # links all turns in Sentry's Conversations view

with sentry_sdk.start_span(
    name=f"invoke_agent {AGENT_NAME}",
    attributes={"sentry.op": OP.GEN_AI_INVOKE_AGENT, SPANDATA.GEN_AI_CONVERSATION_ID: conv_id},
):
    with sentry_sdk.start_span(
        name=f"chat {model}",
        attributes={"sentry.op": OP.GEN_AI_CHAT, SPANDATA.GEN_AI_REQUEST_MODEL: model},
    ) as chat_span:
        chat_span.set_data(SPANDATA.GEN_AI_USAGE_INPUT_TOKENS, in_tokens)
        chat_span.set_data(SPANDATA.GEN_AI_USAGE_OUTPUT_TOKENS, out_tokens)

    with sentry_sdk.start_span(
        name="execute_tool run_code_check",
        attributes={"sentry.op": OP.GEN_AI_EXECUTE_TOOL, SPANDATA.GEN_AI_TOOL_CALL_ARGUMENTS: args_json},
    ) as tool_span:
        # On malformed payload, Sentry records status="error", error.type="ValueError",
        # and captures linked Issue MAIXO-SENTRY-CHALLENGE-1 with readable stack frames.
        ...
```

### Live Sentry Trace Waterfall — Broken Loop (`9ec86fbfca784640a2fa66ef76b3f368`)

In Sentry's Trace Waterfall for the unfixed run (`3.71s`, `16` spans, `1` linked issue), every failed `run_code_check` tool call triggers a `gen_ai.handoff` bounce and makes each successive `gen_ai.chat` call visibly heavier (`202.86ms → 739.26ms → 1.12s → 1.53s`) as prompt history snowballs to **2,148 tokens**:

![Live Sentry Trace Waterfall — Broken Loop Snowball](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/screenshots/sentry_live_broken_trace.png)

### Live Sentry Trace Waterfall — Fixed Run (`3403d87acb1f43cb959cadf1560044ae`)

After applying the guardrails exposed by that trace, the exact same loaded local model completes in **514.06ms** across **5 clean spans** with **0 issues** and **80 total tokens**:

![Live Sentry Trace Waterfall — Clean Fixed Run](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/screenshots/sentry_live_fixed_trace.png)

### Live Sentry AI Conversations — Broken vs. Fixed Side by Side

In Sentry's **Explore → Agents → Conversations** view, the fixed conversation (`maixo-conv-9aa041b0`: `1.00s`, `1` message, **`0` errors**) sits right above the broken conversation (`maixo-conv-3f50aee1`: `4.00s`, `4` messages, **`3` errors**):

![Live Sentry AI Conversations — Broken vs Fixed](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/screenshots/sentry_live_conversations.png)

### Live Sentry AI Agents Overview Dashboard

![Live Sentry AI Agents Overview Dashboard](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/screenshots/sentry_live_agents_overview.png)

### Controlled Local Reproduction Benchmark (Warm `qwen2.5-coder:7b-instruct`)

Apples-to-apples warm runs on the exact same loaded local model (zero cold-start bias):

| Reproduction Metric | Broken Loop (Traced, `--mode broken`) | Fixed with Guardrails (`--mode fixed`) | Measured Improvement |
| :--- | :---: | :---: | :---: |
| **Live Sentry Trace ID** | `9ec86fbfca784640a2fa66ef76b3f368` | `3403d87acb1f43cb959cadf1560044ae` | Verified live in Sentry |
| **Sentry Root Span Duration\*** | `3,711.30 ms` (`16` spans) | `514.06 ms` (`5` spans) | **-86.1% (7.2× faster)** |
| **LLM Calls (`gen_ai.chat`)** | `4` | `1` | **-75% calls** |
| **Failed Tool Calls (`gen_ai.execute_tool`)** | `3` (linked Issue `MAIXO-SENTRY-CHALLENGE-1`) | `0` | **-100% errors** |
| **Agent Handoffs (`gen_ai.handoff`)** | `3` (bounce retries) | `1` (clean sign-off) | **-66.7% handoffs** |
| **Real Tokens (Input / Output / Total)** | `2,072 / 76 / 2,148` | `47 / 33 / 80` | **-2,068 tokens (-96.3%)** |

*\*Note: Sentry's Conversations table rounds end-to-end conversation timespans to whole seconds (`4.00s` vs `1.00s`), matching the exact root span durations (`3,711.30ms` vs `514.06ms`) shown in the trace waterfalls above.*

## Act 3 — Four Guardrails Targeting Runaway Loops

![Four Permanent Guardrails](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/slides/v7_05_prevent_next_time.png)

Sentry revealed the retry pattern; these four application guardrails eliminate the failure modes behind both the local tool loop and the historical quota-retry storm:

1. **Pre-call tool schema validation:** Validate required keys (`target_path` and `checks`) *before* invoking tools so malformed payloads never trigger a retry loop.
2. **Quota & duplicate-error circuit breaker:** Immediately halt `402 Payment Required` and repeated identical tool failures instead of firing thousands of wasted retries.
3. **Compact handoff summaries:** Pass structured check results across `gen_ai.handoff` instead of re-reading growing raw context on every turn.
4. **Always-on Sentry Agent Tracing & alerts:** Keep AI Spans, Tool Errors, and Conversations live so runaway loops surface in minutes instead of after the budget is gone.

### Reproduce Locally ($0 API Cost)

```bash
git clone https://github.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public.git
cd sentry-agent-tracing-challenge-maixo-public
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # add your SENTRY_DSN

# Run with a real local open-weight model via Ollama:
export MAIXO_BACKEND=ollama
export MAIXO_MODEL=qwen2.5-coder:7b-instruct
./scripts/run_live_traces.sh

# Or run offline deterministic tests (no DSN or Ollama required):
.venv/bin/pytest tests/ -v
```

## Bonus: Conversations, Broken Tool Calls & Wasted Tokens

- **Conversations:** Both runs are grouped under `gen_ai.conversation.id` (`maixo-conv-3f50aee1` vs. `maixo-conv-9aa041b0`), letting us compare the 4-message / 3-error retry conversation right next to the 1-message / 0-error fixed conversation inside Sentry's **Conversations** view (screenshot above).
- **Broken Tool Calls:** Every malformed `run_code_check` call sets `status="error"`, `error.type="ValueError"`, and `gen_ai.tool.call.arguments` so Sentry's **Tools** view and linked Issue (`MAIXO-SENTRY-CHALLENGE-1`) pinpoint the exact bad payload immediately.
- **Wasted Tokens:** Sentry's **Models** and **AI Spans** views exposed the compounding prompt-history snowball (`202.86ms → 739.26ms → 1.12s → 1.53s`, `2,148` tokens)—cutting warm reproduction token burn by **96.3%** (`2,148 → 80`) and span duration by **86.1%** (`3.71s → 0.51s`).
