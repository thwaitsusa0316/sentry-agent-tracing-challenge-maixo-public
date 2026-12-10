#!/usr/bin/env bash
# Run both harness modes against a live Sentry project (requires SENTRY_DSN).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ -z "${SENTRY_DSN:-}" ]] && [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi
if [[ -z "${SENTRY_DSN:-}" ]]; then
  echo "SENTRY_DSN is not set. Copy .env.example to .env or export SENTRY_DSN." >&2
  exit 1
fi
BACKEND="${MAIXO_BACKEND:-simulated}"
MODEL_ARGS=()
if [[ -n "${MAIXO_MODEL:-}" ]]; then
  MODEL_ARGS=(--model "$MAIXO_MODEL")
fi
echo "Running broken two-agent trace (backend=$BACKEND)..."
.venv/bin/python src/traced_maixo_agent.py --mode broken --backend "$BACKEND" "${MODEL_ARGS[@]}"
echo "Running fixed two-agent trace (backend=$BACKEND)..."
.venv/bin/python src/traced_maixo_agent.py --mode fixed --backend "$BACKEND" "${MODEL_ARGS[@]}"
echo "Done. Open Sentry → Dashboards → AI Agents and Conversations to compare runs."