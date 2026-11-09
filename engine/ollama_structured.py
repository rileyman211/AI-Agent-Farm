"""Optional Ollama JSON-schema envelopes for local agents.

The default remains Ollama's established 'json' mode. Set
ULTRON_OLLAMA_OUTPUT_FORMAT=schema only after local canary validation.
The host still checks real writes, permission scopes, and semantic quality.
"""
from __future__ import annotations


WRITES = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
    },
}


def output_format(context, requested="json"):
    if str(requested or "").strip().lower() != "schema":
        return "json"
    context = context if isinstance(context, dict) else {}
    role = str(context.get("agent_id") or context.get("agent") or "").lower()
    if role in ("watchdog", "qa"):
        return {
            "type": "object",
            "properties": {
                "decision": {"type": "string", "enum": ["PASS", "REVISE"]},
                "reasons": {"type": "array", "items": {"type": "string"}},
                "instructions": {"type": "string"},
                "inspected_paths": {"type": "array", "items": {"type": "string"}},
                "writes": WRITES,
            },
            "required": ["decision", "reasons", "instructions", "inspected_paths"],
        }
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "writes": WRITES,
            "host_actions": {"type": "array", "items": {"type": "object"}},
        },
        "required": ["summary", "writes"],
    }
