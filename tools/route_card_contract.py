"""Strict, side-effect-free preflight for ULTRON's per-task tool/model route cards.

This validates the plan only. It does not grant shell permissions, execute code,
apply GitHub labels or establish that an actual Windows command ran.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from typing import Any

COMPONENTS = {"chatgpt", "github_bridge", "openclaw", "ultron", "python", "powershell", "file_renderer", "qa", "owner"}
MODELS = {"none", "gpt-6", "qwen3:8b", "qwen3:14b"}
REQUIRED = ("task", "inputs", "steps", "expected_outputs", "qa", "permissions", "cost", "failure_policy", "next_action")
STEP_FIELDS = ("component", "tool", "model", "action", "why", "output")


def validate_route_card(card: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(card, dict):
        return ["route card must be a JSON object"]
    for field in REQUIRED:
        if field not in card:
            errors.append(f"missing field: {field}")
    for key in ("task", "failure_policy", "next_action"):
        if not isinstance(card.get(key), str) or not card[key].strip():
            errors.append(f"{key} must be nonempty text")
    if not isinstance(card.get("inputs"), list):
        errors.append("inputs must be a list (empty only for genuine no-input tasks)")
    if not isinstance(card.get("expected_outputs"), list) or not card["expected_outputs"]:
        errors.append("expected_outputs must specify real outputs")
    if not isinstance(card.get("qa"), list) or not card["qa"]:
        errors.append("qa must list independent checks")
    if not isinstance(card.get("permissions"), dict):
        errors.append("permissions must explicitly specify allowed scope and approvals")
    else:
        for field in ("scope", "requires_owner_approval", "prohibited_actions"):
            if field not in card["permissions"]:
                errors.append(f"permissions.{field} required")
        if not isinstance(card["permissions"].get("requires_owner_approval"), bool):
            errors.append("permissions.requires_owner_approval must be boolean")
        if not isinstance(card["permissions"].get("prohibited_actions"), list):
            errors.append("permissions.prohibited_actions must be list")
    if not isinstance(card.get("cost"), dict) or "paid_api_allowed" not in card.get("cost", {}):
        errors.append("cost.paid_api_allowed explicitly required")
    elif not isinstance(card["cost"]["paid_api_allowed"], bool):
        errors.append("cost.paid_api_allowed must be boolean")
    steps = card.get("steps")
    if not isinstance(steps, list) or not steps:
        errors.append("steps must be a nonempty list")
    elif len(steps) > 12:
        errors.append("steps exceeds 12; split task into bounded scopes")
    else:
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                errors.append(f"steps[{i}] must be an object")
                continue
            for key in STEP_FIELDS:
                if not isinstance(step.get(key), str) or not step[key].strip():
                    errors.append(f"steps[{i}].{key} must be nonempty text")
            if step.get("component") not in COMPONENTS:
                errors.append(f"steps[{i}].component not in explicit allowlist")
            if step.get("model") not in MODELS:
                errors.append(f"steps[{i}].model must be explicit recognized model or none")
            if step.get("component") in {"python", "powershell", "file_renderer", "qa"} and step.get("model") != "none":
                errors.append(f"steps[{i}] deterministic tool must have model=none")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a route card without executing anything")
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        card = json.loads(args.file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"passed": False, "errors": [str(exc)]}))
        return 2
    errors = validate_route_card(card)
    print(json.dumps({"passed": not errors, "errors": errors}, indent=2))
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
