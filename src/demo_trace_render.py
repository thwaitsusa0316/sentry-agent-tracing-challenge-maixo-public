"""Render Sentry Agent Tracing-style screenshots from offline span capture."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import json as _json
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from src.traced_maixo_agent import TraceRunSummary, run_traced_agent

FAKE_DSN = "https://public@o4500000000000000.ingest.us.sentry.io/0"


@dataclass(frozen=True)
class SpanNode:
    span_id: str
    parent_span_id: Optional[str]
    name: str
    op: str
    status: str


class _CaptureTransport(Transport):
    def __init__(self) -> None:
        super().__init__(options={"dsn": FAKE_DSN})
        self.envelopes: List[Envelope] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.envelopes.append(envelope)


def _attr_str(attrs: Dict[str, Any], key: str) -> str:
    raw = attrs.get(key)
    if isinstance(raw, dict) and "value" in raw:
        return str(raw["value"])
    if raw is None:
        return ""
    return str(raw)


def spans_from_envelopes(envelopes: List[Envelope]) -> List[SpanNode]:
    nodes: List[SpanNode] = []
    for env in envelopes:
        for item in env.items:
            if item.type != "span":
                continue
            payload = json.loads(item.get_bytes().decode("utf-8"))
            batch: List[dict[str, Any]]
            if isinstance(payload.get("items"), list):
                batch = payload["items"]
            else:
                batch = [payload]
            for span in batch:
                attrs = span.get("attributes") or {}
                nodes.append(
                    SpanNode(
                        span_id=str(span.get("span_id", "")),
                        parent_span_id=span.get("parent_span_id"),
                        name=str(span.get("name", "")),
                        op=_attr_str(attrs, "sentry.op"),
                        status=str(span.get("status", "ok")),
                    )
                )
    return nodes


def capture_mode_run(mode: str) -> Tuple[List[SpanNode], TraceRunSummary]:
    transport = _CaptureTransport()
    summary = run_traced_agent(
        mode=mode,
        dsn=FAKE_DSN,
        transport=transport,
        conversation_id=f"demo-{mode}",
    )
    return spans_from_envelopes(transport.envelopes), summary


def _ordered_tree(spans: List[SpanNode]) -> List[Tuple[int, SpanNode]]:
    by_id = {s.span_id: s for s in spans if s.span_id}
    children: Dict[str, List[SpanNode]] = {}
    roots: List[SpanNode] = []
    for s in spans:
        pid = s.parent_span_id
        if pid and pid in by_id:
            children.setdefault(pid, []).append(s)
        else:
            roots.append(s)
    ordered: List[Tuple[int, SpanNode]] = []

    def walk(node: SpanNode, depth: int) -> None:
        ordered.append((depth, node))
        for child in children.get(node.span_id, []):
            walk(child, depth + 1)

    for root in roots:
        walk(root, 0)
    if not ordered:
        for s in spans:
            ordered.append((0, s))
    return ordered


def render_trace_screenshot(
    mode: str,
    spans: List[SpanNode],
    summary: TraceRunSummary,
    out_path: Path,
    *,
    width: int = 1920,
    height: int = 1080,
) -> None:
    from PIL import Image, ImageDraw, ImageFont

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (width, height), (18, 20, 26))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Menlo.ttc", 22)
        font_sm = ImageFont.truetype("/System/Library/Fonts/Supplemental/Menlo.ttc", 18)
        font_title = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 32)
    except OSError:
        font = ImageFont.load_default()
        font_sm = font
        font_title = font

    title = f"Sentry Agent Tracing — {mode.upper()} mode"
    draw.text((40, 28), title, fill=(236, 240, 255), font=font_title)
    draw.text(
        (40, 78),
        f"conversation {summary.conversation_id}  |  {summary.model_calls} model calls  |  "
        f"{summary.failed_tool_calls} failed tools  |  {summary.total_tokens} tokens  |  "
        f"{summary.duration_ms} ms",
        fill=(160, 170, 195),
        font=font_sm,
    )
    draw.line((40, 118, width - 40, 118), fill=(55, 60, 78), width=2)
    y = 140
    for depth, node in _ordered_tree(spans):
        indent = 32 * depth
        color = (255, 120, 120) if node.status == "error" else (140, 220, 170)
        op_color = (120, 180, 255)
        label = f"{'  ' * depth}▸ {node.op}"
        draw.text((40 + indent, y), label, fill=op_color, font=font_sm)
        draw.text((40 + indent + 280, y), node.name, fill=color, font=font)
        if node.status == "error":
            draw.text((width - 200, y), "ERROR", fill=(255, 90, 90), font=font_sm)
        y += 34
        if y > height - 80:
            draw.text((40, y), "… additional spans truncated for layout", fill=(130, 130, 150), font=font_sm)
            break

    draw.text(
        (40, height - 50),
        "Rendered from captured gen_ai.* spans (same envelope shape as live Sentry AI Agents traces).",
        fill=(110, 115, 130),
        font=font_sm,
    )
    img.save(out_path)


def render_comparison_slide(
    broken: TraceRunSummary,
    fixed: TraceRunSummary,
    out_path: Path,
    *,
    width: int = 1920,
    height: int = 1080,
) -> None:
    from PIL import Image, ImageDraw, ImageFont

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (width, height), (12, 14, 22))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 40)
        font_body = ImageFont.truetype("/System/Library/Fonts/Supplemental/Menlo.ttc", 28)
    except OSError:
        font = ImageFont.load_default()
        font_body = font

    token_reduction = broken.total_tokens - fixed.total_tokens
    token_pct = round(100.0 * token_reduction / broken.total_tokens, 1) if broken.total_tokens else 0.0
    lat_reduction = round(broken.duration_ms - fixed.duration_ms, 2)

    draw.text((80, 60), "maiXo verify agent: broken vs fixed", fill=(240, 244, 255), font=font)
    lines = [
        f"BROKEN  →  model calls: {broken.model_calls}   failed tools: {broken.failed_tool_calls}   "
        f"tokens: {broken.total_tokens}   latency: {broken.duration_ms} ms",
        f"FIXED   →  model calls: {fixed.model_calls}   failed tools: {fixed.failed_tool_calls}   "
        f"tokens: {fixed.total_tokens}   latency: {fixed.duration_ms} ms",
        "",
        f"Measured improvement: −{token_reduction} tokens ({token_pct}%)   −{lat_reduction} ms latency",
        "Fix: schema-validated tool payloads + bounded retries + deduplicated context.",
    ]
    y = 200
    for line in lines:
        draw.text((80, y), line, fill=(200, 210, 230), font=font_body)
        y += 56
    img.save(out_path)


def write_summaries_json(
    broken: TraceRunSummary,
    fixed: TraceRunSummary,
    out_path: Path,
) -> None:
    payload = {
        "broken": broken.__dict__,
        "fixed": fixed.__dict__,
        "token_reduction": broken.total_tokens - fixed.total_tokens,
        "latency_reduction_ms": round(broken.duration_ms - fixed.duration_ms, 2),
    }
    out_path.write_text(_json.dumps(payload, indent=2) + "\n", encoding="utf-8")