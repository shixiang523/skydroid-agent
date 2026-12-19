"""Fast Decider - cheap, structured judgements that must not wait for the 6B planner.

Answers four questions:
  1. Is this utterance addressed to the agent?
  2. Did the last action actually change the screen as expected?
  3. Has the plan gone stale (screen changed underneath us)?
  4. Is the task done?
"""
from __future__ import annotations

from dataclasses import dataclass

from .models import Action, UIFrame

WAKE_WORDS = ("小飞", "助手", "hey skydroid", "hey dive", "ok google")


@dataclass
class Decision:
    addressed: bool = True
    step_done: bool = False
    stale: bool = False
    task_done: bool = False
    reason: str = ""


class FastDecider:
    def __init__(self, require_wake_word: bool = False):
        self.require_wake_word = require_wake_word

    def is_addressed(self, utterance: str) -> bool:
        if not self.require_wake_word:
            return True
        lowered = utterance.lower()
        return any(w in lowered for w in WAKE_WORDS)

    def is_step_done(self, before: UIFrame, after: UIFrame, action: Action) -> bool:
        if action.op == "done":
            return True
        if action.op in ("wait_for",):
            return True
        if action.op == "type":
            return action.text.strip().lower() in after.screen_text.lower()
        if action.op == "click":
            return before.fingerprint != after.fingerprint
        if action.op in ("scroll", "swipe"):
            return before.fingerprint != after.fingerprint
        if action.op == "press":
            return before.fingerprint != after.fingerprint
        if action.op == "open_app":
            target = action.app.strip().lower()
            return target in after.app.lower() or target in after.screen_text.lower()
        return before.fingerprint != after.fingerprint

    def is_stale(self, action: Action, current_version: int) -> bool:
        # A higher version means the screen changed since the action was planned.
        return action.observation_version < current_version

    def judge(
        self,
        utterance: str,
        before: UIFrame,
        after: UIFrame,
        action: Action,
        current_version: int,
    ) -> Decision:
        return Decision(
            addressed=self.is_addressed(utterance),
            step_done=self.is_step_done(before, after, action),
            stale=self.is_stale(action, current_version),
            reason=f"observed v{action.observation_version} -> v{current_version}",
        )
