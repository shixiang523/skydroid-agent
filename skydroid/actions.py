"""Restricted action DSL.

The model never emits arbitrary shell or code. It can only name one of a
small set of operations, and every operation is validated before the safety
gate sees it.
"""
from __future__ import annotations

import time
import uuid
from typing import Any

from .models import Action, ActionStatus, RiskLevel, TargetKind, UIFrame

ALLOWED_OPS = frozenset(
    {"click", "type", "press", "scroll", "swipe", "wait_for", "done", "open_app"}
)
MAX_BATCH = 8
MAX_TEXT_LEN = 500
VALID_KEYS = frozenset(
    {"back", "home", "enter", "tab", "escape", "volume_up", "volume_down", "power"}
)
VALID_DIRECTIONS = frozenset({"up", "down", "left", "right"})


def validate(action: Action, frame: UIFrame, session_id: int, sequence: int) -> tuple[bool, str]:
    """Return (ok, reason). Runs entirely locally with no I/O."""
    if action.op not in ALLOWED_OPS:
        return False, f"unsupported op: {action.op!r}"

    if action.op == "click":
        target = action.target or {}
        kind = target.get("kind")
        if kind == TargetKind.POINT.value:
            x, y = target.get("x"), target.get("y")
            if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                return False, "point target needs numeric x and y"
            if not (0 <= x <= 1000 and 0 <= y <= 1000):
                return False, f"point out of 0-1000 range: {(x, y)}"
        elif kind in (TargetKind.ACCESSIBILITY_ID.value, TargetKind.TEXT.value):
            if not str(target.get("id", "")).strip():
                return False, "target needs an id"
        else:
            return False, f"unknown target kind: {kind!r}"

    if action.op == "type" and not action.text:
        return False, "type action needs text"
    if len(action.text) > MAX_TEXT_LEN:
        return False, f"text too long ({len(action.text)} > {MAX_TEXT_LEN})"
    if action.op == "press" and action.key not in VALID_KEYS:
        return False, f"unsupported key: {action.key!r}"
    if action.op in ("scroll", "swipe") and action.direction not in VALID_DIRECTIONS:
        return False, f"unsupported direction: {action.direction!r}"
    if action.op == "open_app" and not action.app.strip():
        return False, "open_app needs an app name"

    action.sequence = sequence
    action.session_id = session_id
    action.observation_version = frame.frame_id
    action.status = ActionStatus.VALIDATED
    if not action.idempotency_key:
        action.idempotency_key = uuid.uuid4().hex[:12]
    if not action.deadline_ms:
        action.deadline_ms = int(time.time() * 1000) + 5000
    return True, ""


def validate_batch(actions: list[Action]) -> tuple[bool, str]:
    if len(actions) > MAX_BATCH:
        return False, f"batch has {len(actions)} actions, limit is {MAX_BATCH}"
    seen: set[str] = set()
    for action in actions:
        if action.idempotency_key in seen:
            return False, "duplicate idempotency key in batch"
        seen.add(action.idempotency_key)
    return True, ""


def resolve_target(action: Action, frame: UIFrame) -> tuple[int, int] | str | None:
    """Turn a symbolic target into real coordinates / element id on the current frame."""
    target = action.target or {}
    kind = target.get("kind")
    if kind == TargetKind.POINT.value:
        x = int(round(float(target["x"]) / 1000 * frame.width))
        y = int(round(float(target["y"]) / 1000 * frame.height))
        return (max(0, min(x, frame.width - 1)), max(0, min(y, frame.height - 1)))
    if kind == TargetKind.ACCESSIBILITY_ID.value:
        el = frame.by_id(str(target["id"]))
        return el.id if el and el.actionable and not el.password else None
    if kind == TargetKind.TEXT.value:
        el = frame.find(str(target["id"]))
        return el.id if el and el.actionable and not el.password else None
    return None
