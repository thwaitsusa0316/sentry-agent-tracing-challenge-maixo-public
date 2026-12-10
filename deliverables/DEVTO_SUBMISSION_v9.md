---
title: "635 Million Tokens and 12,390 Failed Calls in Under 10 Hours — How Sentry Agent Tracing Prevents Runaway Loops"
published: false
description: "Without Sentry, a real runaway multi-agent loop burned 635.1M tokens and fired 12,390 failed calls in under 10 hours, wiping out two full accounts. Here is how Sentry Agent Tracing (AI Spans, Handoffs, Tool Errors, Conversations) catches the loop in seconds and cuts per-run token burn by 96.3%."
tags: sentrychallenge, ai, observability, python
cover_image: https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/slides/v7_01_split_summary.png
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/devteam/join-the-sentry-agent-tracing-challenge-3000-in-prizes-across-three-winners-45a4).*

## At a Glance — Without Sentry vs. With Sentry

*Based on a real event using a Claude harness.*

![Without Sentry vs With Sentry](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/slides/v7_01_split_summary.png)

- **Watch the 2-Minute Comparative HD Video Demo:** [Download / Play `maixo_sentry_demo_v7.mp4` (1080p, synced captions)](https://github.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/releases/download/v7/maixo_sentry_demo_v7.mp4) ([Release Page](https://github.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/releases/tag/v7))
- **Public Reproducible Repository:** [thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public](https://github.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public)

| Metric | Without Sentry (Real Incident) | With Sentry (Reproduced & Fixed) | Impact |
| :--- | :---: | :---: | :---: |
| **Tokens Burned** | **635.1M tokens** (`635,094,295`) | **-96.3% per run** (`2,148 → 80`) | Runaway burn eliminated |
| **Failed Retry Calls** | **12,390 failed calls** (`11,115` Grok + `1,275` Cursor) | **0 failed calls** | Circuit breaker stops storms |
| **Time to Impact / Fix** | **< 10 hours** (~7 hrs active burn; 2 accounts drained) | **Caught in seconds** | Immediate trace visibility |
| **Worst Single Session** | **9.82M tokens** (`76` model calls, `179` tool calls) | **80 tokens** (`1` model call, `1` tool call) | **7.2× faster** (`3.71s → 0.51s`) |

## Act 1 — Without Sentry: 635.1 Million Tokens Gone in Under 10 Hours

A few months ago, our automated build-and-verify agent pipeline hit a silent runaway failure across two connected subscriptions (**SuperGrok** and **Cursor**):

- **635.1 million tokens burned** (`635,094,295` exact) in roughly **7 hours of active burn** (< 10 hours wall time) — **91%** of those tokens were repeated context re-reads as growing diffs and transcripts were resent on every turn.
- **12,390 failed retry calls** after quotas ran dry: **11,115** failed Grok sessions hitting `402 Payment Required` (unrecognized as out-of-quota, so the retry loop kept firing) plus **1,275** failed Cursor calls from the exact same runaway.
- **2 full accounts wiped out in a single morning**, with the worst single session burning **9.82 million tokens**, **76 model calls**, and **179 tool calls**.

Because flat logs only showed routine retry output and no live tracer measured per-turn token growth, tool errors, or agent handoffs, the storm stayed invisible until both subscriptions hit zero.

## Act 2 — With Sentry: Catching the Snowball Loop in Seconds

To make sure a 635M-token storm can never happen again, we built a clean, reproducible public-safe **maiXo build-and-verify** two-agent harness ([`src/traced_maixo_agent.py`](https://github.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/blob/main/src/traced_maixo_agent.py)) instrumented with **Sentry Python SDK 3.0.2 Agent Tracing** running on a **real local open-weight model (`qwen2.5-coder:7b-instruct` via Ollama, $0 API cost)**:

- **`gen_ai.invoke_agent`** — wraps the full two-agent run with total token counts and mode metadata.
- **`gen_ai.chat`** — traces every real Ollama LLM call with actual `prompt_eval_count` and `eval_count` token usage, input/output messages, and tool definitions.
- **`gen_ai.execute_tool`** — traces `run_code_check` with `gen_ai.tool.call.arguments`, `gen_ai.tool.call.result`, and `status="error"` + `error.type="ValueError"` on malformed tool calls.
- **`gen_ai.handoff`** — traces every Builder → Verifier handoff with reason and context size (`maixo.handoff.context_chars`).
- **Conversations & Issues** — groups every turn under a shared `gen_ai.conversation.id` via `set_conversation_id()` and captures the schema `ValueError` as linked Sentry Issue **`MAIXO-SENTRY-CHALLENGE-1`** with readable Python stack frames.

### Live Sentry Trace Waterfall — Watching the Prompt Snowball in Real Time

In Sentry's Trace Waterfall for `9ec86fbfca784640a2fa66ef76b3f368`, the exact runaway pattern jumps off the screen: each failed `run_code_check` tool call triggers a `gen_ai.handoff` bounce and makes the next `gen_ai.chat` call visibly slower and heavier (`202.86ms → 739.26ms → 1.12s → 1.53s`):

![Live Sentry Trace Waterfall — Broken Loop Snowball](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/screenshots/sentry_live_broken_trace.png)

### Live Sentry AI Conversations — Broken Run vs. Fixed Run Side by Side

In Sentry's **Explore → Agents → Conversations** view, the broken conversation (`maixo-conv-3f50aee1`: `4.00s`, `4` messages, **`3` errors**) sits right underneath the fixed conversation (`maixo-conv-9aa041b0`: `1.00s`, `1` message, **`0` errors**):

![Live Sentry AI Conversations — Broken vs Fixed](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/screenshots/sentry_live_conversations.png)

### Live Sentry AI Agents Overview Dashboard

![Live Sentry AI Agents Overview Dashboard](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/screenshots/sentry_live_agents_overview.png)

### Side-by-Side Local Open-Weight Benchmark (Warm `qwen2.5-coder:7b-instruct`)

Apples-to-apples warm runs on the exact same loaded local model (zero cold-start bias):

| Metric | Broken Loop (`--mode broken`) | Fixed with Guardrails (`--mode fixed`) | Verified Improvement |
| :--- | :---: | :---: | :---: |
| **Live Sentry Trace ID** | `9ec86fbfca784640a2fa66ef76b3f368` | `3403d87acb1f43cb959cadf1560044ae` | Verified live in Sentry |
| **Sentry Span Duration** | `3,711.30 ms` | `514.06 ms` | **-86.1% (7.2× faster)** |
| **LLM Calls (`gen_ai.chat`)** | `4` | `1` | **-75% calls** |
| **Failed Tool Calls (`gen_ai.execute_tool`)** | `3` | `0` | **-100% errors** |
| **Agent Handoffs (`gen_ai.handoff`)** | `3` (bounce retries) | `1` (clean sign-off) | **-66.7% handoffs** |
| **Real Tokens (Input / Output / Total)** | `2,072 / 76 / 2,148` | `47 / 33 / 80` | **-2,068 tokens (-96.3%)** |

## Act 3 — Four Permanent Guardrails Preventing the Next 635M-Token Burn

![Four Permanent Guardrails](https://raw.githubusercontent.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public/main/deliverables/demo/slides/v7_05_prevent_next_time.png)

Guided directly by the Sentry AI Spans waterfall, Tool Errors, and Conversations replay, we added four permanent guardrails:

1. **Pre-call tool schema validation:** Validate required keys (`target_path` and `checks`) *before* invoking tools so malformed payloads never trigger a retry loop.
2. **Quota & duplicate-error circuit breaker:** Immediately halt `402 Payment Required` and repeated identical tool failures instead of firing 12,390 failed calls.
3. **Compact handoff summaries:** Pass structured check results across `gen_ai.handoff` instead of re-reading 91% repeated raw context.
4. **Always-on Sentry Agent Tracing & alerts:** Keep AI Spans, Tool Errors, and Conversations live so runaway loops surface in minutes instead of after the budget is gone.

### Reproduce Locally ($0 API Cost)

```bash
git clone https://github.com/thwaitsusa0316/sentry-agent-tracing-challenge-maixo-public.git
cd sentry-agent-tracing-challenge-maixo-public
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # add your SENTRY_DSN
# Run with a real local open-weight model via Ollama:
MAIXO_BACKEND=ollama MAIXO_MODEL=qwen2.5-coder:7b-instruct ./scripts/run_live_traces.sh
# Or run offline deterministic tests (no DSN or Ollama required):
.venv/bin/pytest tests/ -v
```

## Bonus: Conversations, Broken Tool Calls & Wasted Tokens

- **Conversations:** Both runs are grouped under `gen_ai.conversation.id` (`maixo-conv-3f50aee1` vs. `maixo-conv-9aa041b0`), letting us replay the multi-turn Builder ↔ Verifier ping-pong next to the clean single-pass conversation inside Sentry's **Conversations** view (screenshot above).
- **Broken Tool Calls:** Every malformed `run_code_check` call sets `status="error"`, `error.type="ValueError"`, and `gen_ai.tool.call.arguments` so Sentry's **Tools** view and linked Issue (`MAIXO-SENTRY-CHALLENGE-1`) pinpoint the exact bad payload immediately.
- **Wasted Tokens:** Sentry's **Models** and **AI Spans** views exposed the compounding prompt-history snowball (`202.86ms → 739.26ms → 1.12s → 1.53s`)—cutting warm run consumption by **96.3%** (`2,148 → 80` tokens) and latency by **86.1%** (`3.71s → 0.51s`), directly preventing another 635.1M-token outage.
