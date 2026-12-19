"""Planner layer.

The real deployment plugs a 6B local model into `LocalModelPlanner`. It only
handles multi-step planning - never latency-critical decisions. Here we also
ship a scripted planner so the whole loop can be exercised without a phone or
a downloaded model.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

from .models import UIFrame

SYSTEM_PROMPT = """You are a phone automation planner. Output ONE action per turn as JSON.
Allowed ops: click, type, press, scroll, swipe, wait_for, done, open_app.
click target: {"kind":"accessibility_id","id":"..."} or {"kind":"point","x":0-1000,"y":0-1000}
Keys for press: back, home, enter, tab, escape.
Never output credentials, payment confirmation, or deletion without user approval.
The screen state is given as an accessibility tree. Pick the next single action.
Return only JSON like: {"op":"click","target":{"kind":"accessibility_id","id":"x"},"reason":"..."}
"""


class Planner(Protocol):
    def next_action(
        self, goal: str, frame: UIFrame, history: list[dict[str, Any]]
    ) -> Optional[dict[str, Any]]: ...


@dataclass
class ScriptStep:
    match_app: str
    action: dict[str, Any]


@dataclass
class ScriptedPlanner:
    """Deterministic task scripts for the local demo."""

    scripts: dict[str, list[ScriptStep]] = field(default_factory=dict)
    cursor: int = 0
    calls: int = 0

    def next_action(
        self, goal: str, frame: UIFrame, history: list[dict[str, Any]]
    ) -> Optional[dict[str, Any]]:
        self.calls += 1
        script = self._match_script(goal)
        if script is None:
            return {"op": "done", "reason": "no script matched"}
        if self.cursor >= len(script):
            return {"op": "done", "reason": "script complete"}
        step = script[self.cursor]
        if step.match_app and step.match_app.lower() not in frame.app.lower():
            return {"op": "wait_for", "reason": f"waiting for {step.match_app}"}
        self.cursor += 1
        return dict(step.action)

    def reset(self) -> None:
        self.cursor = 0
        self.calls = 0

    def _match_script(self, goal: str) -> Optional[list[ScriptStep]]:
        lowered = goal.lower()
        for key, script in self.scripts.items():
            if key in lowered:
                return script
        return None


def default_scripts() -> dict[str, list[ScriptStep]]:
    """Three demo tasks: multi-step UI navigation, external side effect, no-match."""
    return {
        "wifi": [
            ScriptStep("", {"op": "open_app", "app": "设置", "reason": "open settings"}),
            ScriptStep("设置", {"op": "click", "target": {"kind": "accessibility_id", "id": "net"}, "reason": "network section"}),
            ScriptStep("网络", {"op": "click", "target": {"kind": "accessibility_id", "id": "wifi"}, "reason": "wifi page"}),
            ScriptStep("wi-fi", {"op": "click", "target": {"kind": "accessibility_id", "id": "wifi_switch"}, "reason": "toggle wifi on"}),
            ScriptStep("wi-fi", {"op": "done", "reason": "wifi enabled"}),
        ],
        "发消息": [
            ScriptStep("", {"op": "open_app", "app": "微信", "reason": "open chat"}),
            ScriptStep("微信", {"op": "click", "target": {"kind": "accessibility_id", "id": "msg_input"}, "reason": "focus input"}),
            ScriptStep("微信", {"op": "type", "text": "晚点回你", "reason": "draft reply"}),
            ScriptStep("微信", {"op": "click", "target": {"kind": "accessibility_id", "id": "send"}, "reason": "send message"}),
            ScriptStep("微信", {"op": "done", "reason": "message sent"}),
        ],
    }


class LocalModelPlanner:
    """HTTP call to an Ollama-compatible local 6B model (e.g. Qwen3 6B / Sico-GUI 9B).

    Runs on-device. The 6B model is called once per planning step, never for
    the fast decider or for tasks a shortcut can handle.
    """

    def __init__(
        self,
        model: str = "qwen3:6b",
        base_url: str = "http://127.0.0.1:11434",
        timeout: float = 8.0,
    ):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.calls = 0

    def next_action(
        self, goal: str, frame: UIFrame, history: list[dict[str, Any]]
    ) -> Optional[dict[str, Any]]:
        self.calls += 1
        prompt = (
            f"GOAL: {goal}\n\nCURRENT SCREEN (frame {frame.frame_id}, app {frame.app}):\n"
            f"{frame.describe()}\n\nRECENT ACTIONS:\n{json.dumps(history[-4:], ensure_ascii=False)}\n\n"
            "Return the single next action as JSON."
        )
        payload = json.dumps(
            {
                "model": self.model,
                "prompt": prompt,
                "system": SYSTEM_PROMPT,
                "stream": False,
                "options": {"temperature": 0.1, "num_predict": 160},
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data.get("response", "")
        match = re.search(r"\{[^}]+\}", text, re.S)
        if not match:
            return {"op": "wait_for", "reason": "planner returned no JSON"}
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return {"op": "wait_for", "reason": "planner JSON invalid"}
        parsed.setdefault("source", "planner")
        return parsed
