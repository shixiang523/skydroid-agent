"""Local shortcut layer - the biggest speed lever.

Before any model call: if the command maps to a built-in operation, dispatch
it directly. No screenshot, no vision model, no network. This is what gets a
"scroll down" response down to ~270 ms instead of ~1.2 s.
"""
from __future__ import annotations

import re
from typing import Optional

from .models import Action, RiskLevel, UIFrame

SCROLL_PAT = re.compile(
    r"^(?:向下|往上|往上滚|往下滚|向下滚动|向上滚动|scroll\s*(?:up|down)|swipe\s*(?:up|down))$",
    re.I,
)
BACK_PAT = re.compile(r"^(?:返回|回去|后退|go\s*back|back)$", re.I)
HOME_PAT = re.compile(r"^(?:回主页|回到桌面|home|go\s*home)$", re.I)
STOP_PAT = re.compile(r"^(?:停|停止|停一下|别动|stop|cancel|abort)$", re.I)
OPEN_PAT = re.compile(r"^(?:打开|开一下|open|launch)\s+(.+)$", re.I)
TYPE_PAT = re.compile(r"^(?:输入|键入|type|write)\s+(.+)$", re.I)
CLICK_PAT = re.compile(r"^(?:点击|点一下|点|click|tap|press)\s+(.+)$", re.I)


def try_local_shortcut(utterance: str, frame: UIFrame) -> Optional[Action]:
    text = utterance.strip()
    if not text:
        return None

    if STOP_PAT.match(text):
        return Action(op="stop", reason="user stop command", source="shortcut", risk=RiskLevel.R0_READ)

    if SCROLL_PAT.match(text):
        lowered = text.lower()
        direction = "down" if ("下" in text or "down" in lowered) else "up"
        return Action(
            op="scroll", direction=direction, amount=600,
            reason="local scroll shortcut", source="shortcut", risk=RiskLevel.R1_REVERSIBLE,
        )

    if BACK_PAT.match(text):
        return Action(op="press", key="back", reason="local back shortcut",
                      source="shortcut", risk=RiskLevel.R1_REVERSIBLE)
    if HOME_PAT.match(text):
        return Action(op="press", key="home", reason="local home shortcut",
                      source="shortcut", risk=RiskLevel.R1_REVERSIBLE)

    m = OPEN_PAT.match(text)
    if m:
        return Action(op="open_app", app=m.group(1).strip(), reason="local open shortcut",
                      source="shortcut", risk=RiskLevel.R1_REVERSIBLE)

    m = TYPE_PAT.match(text)
    if m:
        return Action(op="type", text=m.group(1).strip(), reason="local type shortcut",
                      source="shortcut", risk=RiskLevel.R1_REVERSIBLE)

    m = CLICK_PAT.match(text)
    if m:
        # UI tree first. If the label is on screen we know the exact node id,
        # so no vision model and no coordinate guessing is needed.
        label = m.group(1).strip().strip("\"'“”‘’")
        el = frame.find(label)
        if el and el.actionable and not el.password:
            return Action(
                op="click",
                target={"kind": "accessibility_id", "id": el.id},
                reason=f"ui-tree match for {label!r}",
                source="ui_tree",
                risk=RiskLevel.R1_REVERSIBLE,
            )
    return None
