"""Core data contracts for the control loop.

Every action carries an observation version and a session id so that a
late result from an old session can be discarded instead of landing on
a screen the user has already taken back.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class RiskLevel(int, Enum):
    R0_READ = 0          # look at the screen, read a non-sensitive label
    R1_REVERSIBLE = 1    # scroll, switch tab, open a normal menu
    R2_IMPACTFUL = 2     # edit a draft, move a file, change a setting
    R3_EXTERNAL = 3      # send a message, publish, submit a form
    R4_IRREVERSIBLE = 4  # delete, pay, purchase, enter credentials


class ActionStatus(str, Enum):
    PROPOSED = "PROPOSED"
    VALIDATED = "VALIDATED"
    APPROVED = "APPROVED"
    WAITING_USER = "WAITING_USER"
    DISPATCHED = "DISPATCHED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    VERIFIED = "VERIFIED"
    COMPLETED = "COMPLETED"
    REPLAN = "REPLAN"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class TaskState(str, Enum):
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    RECOVERING = "recovering"
    COMPLETED = "completed"
    ABORTED = "aborted"


class TargetKind(str, Enum):
    ACCESSIBILITY_ID = "accessibility_id"
    POINT = "point"
    TEXT = "text"


@dataclass
class UIElement:
    """One node from the Android accessibility tree."""
    id: str
    role: str
    name: str
    value: str = ""
    bounds: tuple[int, int, int, int] = (0, 0, 0, 0)  # left, top, right, bottom
    actionable: bool = True
    password: bool = False
    editable: bool = False

    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        return ((x1 + x2) // 2, (y1 + y2) // 2)


@dataclass
class UIFrame:
    """A single observation. frame_id is monotonic and timestamp is authoritative."""
    frame_id: int
    captured_at_ms: int
    app: str
    width: int
    height: int
    elements: list[UIElement] = field(default_factory=list)
    screen_text: str = ""
    fingerprint: str = ""

    def find(self, name: str) -> Optional[UIElement]:
        needle = name.strip().lower()
        if not needle:
            return None
        for el in self.elements:
            if needle in el.name.lower() or needle in el.value.lower():
                return el
        return None

    def by_id(self, element_id: str) -> Optional[UIElement]:
        for el in self.elements:
            if el.id == element_id:
                return el
        return None

    def actionable_elements(self) -> list[UIElement]:
        return [el for el in self.elements if el.actionable and not el.password]

    def describe(self) -> str:
        lines = [f"app={self.app}"]
        for el in self.actionable_elements()[:40]:
            lines.append(f"  [{el.id}] {el.role} {el.name!r} value={el.value!r}")
        return "\n".join(lines)


@dataclass
class Action:
    """A single whitelisted device operation."""
    op: str
    target: Optional[dict[str, Any]] = None
    text: str = ""
    key: str = ""
    direction: str = ""
    amount: int = 0
    app: str = ""
    reason: str = ""
    risk: RiskLevel = RiskLevel.R1_REVERSIBLE
    requires_confirmation: bool = False
    sequence: int = 0
    observation_version: int = 0
    session_id: int = 0
    idempotency_key: str = ""
    deadline_ms: int = 0
    source: str = "planner"  # shortcut | ui_tree | vision | planner
    status: ActionStatus = ActionStatus.PROPOSED

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Action":
        risk = data.get("risk", RiskLevel.R1_REVERSIBLE)
        if not isinstance(risk, RiskLevel):
            try:
                risk = RiskLevel(int(risk))
            except (ValueError, TypeError):
                risk = RiskLevel.R1_REVERSIBLE
        return cls(
            op=str(data.get("op", "")),
            target=data.get("target"),
            text=str(data.get("text", "")),
            key=str(data.get("key", "")),
            direction=str(data.get("direction", "")),
            amount=int(data.get("amount", 0) or 0),
            app=str(data.get("app", "")),
            reason=str(data.get("reason", "")),
            risk=risk,
            requires_confirmation=bool(data.get("requires_confirmation", False)),
            source=str(data.get("source", "planner")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "op": self.op,
            "target": self.target,
            "text": self.text,
            "key": self.key,
            "direction": self.direction,
            "amount": self.amount,
            "app": self.app,
            "reason": self.reason,
            "risk": int(self.risk),
            "requires_confirmation": self.requires_confirmation,
            "sequence": self.sequence,
            "observation_version": self.observation_version,
            "session_id": self.session_id,
            "idempotency_key": self.idempotency_key,
            "deadline_ms": self.deadline_ms,
            "source": self.source,
            "status": self.status.value,
        }


@dataclass
class AgentEvent:
    """Streamed to the UI so feedback can appear before the first action lands."""
    type: str
    session_id: int
    at_ms: int
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "session_id": self.session_id,
            "at_ms": self.at_ms,
            **self.payload,
        }
