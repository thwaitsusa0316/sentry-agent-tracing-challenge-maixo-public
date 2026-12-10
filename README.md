# Sentry Agent Tracing Challenge (maiXo)

Submission repository for the [DEV.to Sentry Agent Tracing Challenge](https://dev.to/devteam/join-the-sentry-agent-tracing-challenge-3000-in-prizes-across-three-winners-45a4).

![Without Sentry vs With Sentry](deliverables/demo/slides/v7_01_split_summary.png)

## Real-World Story — Why We Built This

Based on a real runaway multi-agent failure using a Claude harness across two connected subscriptions (**SuperGrok** and **Cursor**):

| Metric | Without Sentry (Real Incident) | With Sentry (Reproduced & Fixed) |
| :--- | :---: | :---: |
| **Tokens Burned** | **635.1M tokens** (`635,094,295`) | **-96.3% per run** (`2,148 → 80`) |
| **Failed Retry Calls** | **12,390 failed calls** | **0 failed calls** |
| **Time to Impact / Catch** | **< 10 hours** (2 accounts drained) | **Caught in seconds** |
| **Worst Single Session** | **9.82M tokens** (`179` tool calls) | **80 tokens** (`0.51 s`, **7.2× faster**) |

## What Is Included

- **Instrumented Two-Agent Harness (`src/traced_maixo_agent.py`):** Public-safe `Builder ↔ Verifier` agent loop instrumented with **Sentry Python SDK 3.0.2** (`gen_ai.invoke_agent`, `gen_ai.chat`, `gen_ai.execute_tool`, `gen_ai.handoff`, `Conversations`, and linked `Issues`), tested against a real local open-weight model (`qwen2.5-coder:7b-instruct` via Ollama, `$0` API cost).
- **Comparative HD Video Demo:** [`deliverables/demo/maixo_sentry_demo_v7.mp4`](deliverables/demo/maixo_sentry_demo_v7.mp4) (1080p, split-screen opener, 100% synced captions).
- **Live Sentry Trace Receipts:** [`deliverables/demo/live_sentry_receipt_v2.json`](deliverables/demo/live_sentry_receipt_v2.json)
- **DEV.to Article Draft:** [`deliverables/DEVTO_SUBMISSION_v7.md`](deliverables/DEVTO_SUBMISSION_v7.md)

## Reproduce Locally ($0 API Cost)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # add your SENTRY_DSN
# Run with a real local open-weight model via Ollama:
MAIXO_BACKEND=ollama MAIXO_MODEL=qwen2.5-coder:7b-instruct ./scripts/run_live_traces.sh
# Or run offline deterministic tests (no DSN or Ollama required):
.venv/bin/pytest tests/ -v
```
