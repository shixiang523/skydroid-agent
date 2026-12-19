"""The control loop.

Design rules carried over from the Skydive/Freefall/Opensky analyses:
  - observe -> decide -> validate -> safety -> dispatch -> verify
  - never wait for a complete multi-step plan; one action at a time
  - high-frequency checks bypass the 6B planner entirely
  - session counter invalidates late results after a stop or user takeover
  - a click ACK is not a business success; always re-observe and verify
"""
from __future__ import annotations

import time
from typing import Any, Callable, Iterator, Optional

from .actions import validate, validate_batch
from .decider import FastDecider
from .metrics import Metrics, now_ms
from .models import Action, ActionStatus, AgentEvent, TaskState, UIFrame
from .perception import Perception
from .planner import Planner
from .safety import SafetyDecision, SafetyGate
from .shortcuts import try_local_shortcut


class Brain:
    """Runs one goal at a time. Emits events so the UI can show progress live."""

    def __init__(
        self,
        perception: Perception,
        device: Any,
        planner: Planner,
        safety: Optional[SafetyGate] = None,
        decider: Optional[FastDecider] = None,
        confirm_callback: Optional[Callable[[Action, SafetyDecision], bool]] = None,
        max_steps: int = 12,
        vision_locator: Optional[Callable[[str, UIFrame], Optional[dict[str, Any]]]] = None,
        metrics: Optional[Metrics] = None,
    ):
        self.perception = perception
        self.device = device
        self.planner = planner
        self.safety = safety or SafetyGate()
        self.decider = decider or FastDecider()
        self.confirm_callback = confirm_callback
        self.max_steps = max_steps
        self.vision_locator = vision_locator
        self.metrics = metrics or Metrics()

        self.session_id = 0
        self.state = TaskState.COMPLETED
        self._history: list[dict[str, Any]] = []
        self._pending_confirmation: Optional[tuple[Action, SafetyDecision]] = None

    def cancel(self) -> None:
        """Stop the current turn. Late frames/results from the old session are dropped."""
        self.session_id += 1
        self.state = TaskState.ABORTED
        self._pending_confirmation = None

    def confirm(self, approved: bool) -> None:
        if self._pending_confirmation is None:
            return
        action, decision = self._pending_confirmation
        self._pending_confirmation = None
        self.metrics.confirmations += 1
        result = self.safety.confirm(decision, approved)
        if result.allow:
            setattr(action, "_approved", True)
        else:
            action.status = ActionStatus.CANCELLED

    def run(self, goal: str) -> Iterator[AgentEvent]:
        """Generator. Yielded events are safe to render as they arrive."""
        self.session_id += 1
        sid = self.session_id
        self.state = TaskState.RUNNING
        self._history = []
        self.metrics.start()

        yield self._event("feedback", sid, text="收到，我先看一下当前界面")
        self.metrics.feedback()

        # Fastest path: local shortcut, no model call, no screenshot round-trip.
        frame_before, _ = self.perception.observe()
        shortcut = try_local_shortcut(goal, frame_before)
        if shortcut is not None:
            self.metrics.shortcut_calls += 1
            if shortcut.op == "stop":
                yield self._event("cancelled", sid, text="已停止")
                return
            yield from self._execute(shortcut, frame_before, sid, goal)
            return

        for step in range(self.max_steps):
            if self.session_id != sid:
                yield self._event("cancelled", sid, text="会话已取消")
                return
            if self.device.user_takeover:
                self.cancel()
                yield self._event("takeover", sid, text="检测到用户接管，已让出控制")
                return

            frame_before, _ = self.perception.observe()
            if self.session_id != sid:
                yield self._event("cancelled", sid, text="会话已取消")
                return

            if hasattr(self.planner, "calls"):
                self.metrics.planner_calls = self.planner.calls + 1

            raw = self.planner.next_action(goal, frame_before, self._history)
            if not raw:
                yield self._event("done", sid, text="没有可执行动作，任务结束")
                self.state = TaskState.COMPLETED
                return

            action = Action.from_dict(raw)

            # Vision fallback: if the planner only knows a label, let the 2B
            # locator resolve it. This is the ONLY place vision is used.
            if action.op == "click" and isinstance(action.target, dict):
                if action.target.get("kind") == "text" and self.vision_locator:
                    label = str(action.target.get("id", ""))
                    resolved = self.vision_locator(label, frame_before)
                    self.metrics.vision_calls += 1
                    if resolved:
                        action.target = resolved
                        action.source = "vision"
                    else:
                        yield self._event("replan", sid, text=f"视觉未找到 {label!r}")
                        continue

            finished = yield from self._execute(action, frame_before, sid, goal)
            if finished:
                return

        yield self._event("failed", sid, text=f"超过 {self.max_steps} 步仍未完成")
        self.state = TaskState.RECOVERING

    def _execute(self, action: Action, frame: UIFrame, sid: int, goal: str) -> Iterator[bool]:
        """Run one action through validation, safety, dispatch and verification.

        Returns True when the whole task should stop.
        """
        ok, reason = validate(action, frame, sid, len(self._history) + 1)
        if not ok:
            self._history.append({"op": action.op, "result": "invalid", "reason": reason})
            yield self._event("replan", sid, text=f"动作被校验拦截：{reason}")
            return False

        batch_ok, batch_reason = validate_batch([action])
        if not batch_ok:
            yield self._event("replan", sid, text=f"批次校验失败：{batch_reason}")
            return False

        if action.op == "done":
            self.metrics.verified()
            self.state = TaskState.COMPLETED
            yield self._event("done", sid, text=action.reason or "任务完成")
            return True

        decision = self.safety.check(action, frame)
        if not decision.allow:
            self.state = TaskState.ABORTED
            yield self._event("denied", sid, text=f"安全闸门拒绝：{decision.reason}", safety=decision.to_dict())
            return True

        if decision.needs_confirmation and not getattr(action, "_approved", False):
            self.state = TaskState.WAITING_USER
            self._pending_confirmation = (action, decision)
            if self.confirm_callback:
                approved = self.confirm_callback(action, decision)
                self.confirm(approved)
                if not decision.allow and not approved:
                    self.state = TaskState.ABORTED
                    yield self._event("denied", sid, text="用户取消了敏感操作", safety=decision.to_dict())
                    return True
            else:
                yield self._event(
                    "waiting_user", sid, text="需要你确认后再执行",
                    action=action.to_dict(), safety=decision.to_dict(),
                )
                return True

        # Re-check the screen right before dispatch. If it changed while the
        # planner was thinking, the action is based on a stale observation and
        # must be dropped rather than clicked onto the wrong target.
        pre_dispatch, _ = self.perception.observe()
        if self.session_id != sid or self.device.user_takeover:
            action.status = ActionStatus.CANCELLED
            self.cancel()
            yield self._event("takeover", sid, text="用户接管，丢弃未派发动作")
            return True
        if pre_dispatch.fingerprint != frame.fingerprint:
            action.status = ActionStatus.REPLAN
            self._history.append({"op": action.op, "result": "stale-before-dispatch"})
            yield self._event("replan", sid, text="派发前界面已变化，丢弃该动作")
            return False

        started = now_ms()
        ack = self.device.dispatch(action)
        action.status = ActionStatus.DISPATCHED
        self.metrics.actions_dispatched += 1
        self.metrics.action()
        latency = now_ms() - started
        self.metrics.latency(latency)

        # Re-observe after the ACK. A dispatched click is not a completed task.
        frame_after, _ = self.perception.observe()
        if self.session_id != sid or self.device.user_takeover:
            action.status = ActionStatus.CANCELLED
            self.cancel()
            yield self._event("takeover", sid, text="用户接管，丢弃旧会话结果")
            return True

        # After dispatch the screen SHOULD have changed - that is the action taking
        # effect. Staleness was already checked before dispatch, so here we only
        # verify that the expected change happened.
        judgement = self.decider.judge(goal, frame, frame_after, action, self.perception.version)

        if judgement.step_done:
            action.status = ActionStatus.VERIFIED
            self.metrics.verified()
            self._history.append({"op": action.op, "result": "verified", "target": action.target})
            yield self._event(
                "verified", sid, text=f"完成：{action.op}",
                action=action.to_dict(), latency_ms=latency, safety=decision.to_dict(),
            )
        else:
            action.status = ActionStatus.ACKNOWLEDGED
            self._history.append({"op": action.op, "result": "ack_only", "target": action.target})
            yield self._event(
                "ack", sid, text=f"已执行 {action.op}，等待界面确认",
                action=action.to_dict(), latency_ms=latency,
            )
        return False

    @staticmethod
    def _event(kind: str, sid: int, **payload: Any) -> AgentEvent:
        return AgentEvent(type=kind, session_id=sid, at_ms=now_ms(), payload=payload)
