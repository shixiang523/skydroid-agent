"""Latency instrumentation.

Tracks the three numbers that actually describe an agent experience:
  time_to_first_feedback - user sees something happened
  time_to_first_action   - first validated action dispatched
  time_to_verified_success - task reached confirmed state
Plus per-action percentiles (p50/p95/p99), because averages hide the tail.
"""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field
from typing import Any


def now_ms() -> int:
    return int(time.time() * 1000)


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    idx = (len(ordered) - 1) * p
    lo = int(idx)
    hi = min(lo + 1, len(ordered) - 1)
    frac = idx - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


@dataclass
class Metrics:
    task_start_ms: int = 0
    first_feedback_ms: int = 0
    first_action_ms: int = 0
    verified_success_ms: int = 0
    action_latencies_ms: list[float] = field(default_factory=list)
    planner_calls: int = 0
    vision_calls: int = 0
    shortcut_calls: int = 0
    actions_dispatched: int = 0
    confirmations: int = 0

    def start(self) -> None:
        self.task_start_ms = now_ms()

    def feedback(self) -> None:
        if not self.first_feedback_ms:
            self.first_feedback_ms = now_ms()

    def action(self) -> None:
        if not self.first_action_ms:
            self.first_action_ms = now_ms()

    def verified(self) -> None:
        # Keep updating: the task is verified successful when its LAST action
        # lands, not the first one. This makes the end-to-end number honest.
        self.verified_success_ms = now_ms()

    def latency(self, value_ms: float) -> None:
        self.action_latencies_ms.append(value_ms)

    def report(self) -> dict[str, Any]:
        return {
            "time_to_first_feedback_ms": self.first_feedback_ms - self.task_start_ms,
            "time_to_first_action_ms": self.first_action_ms - self.task_start_ms,
            "time_to_verified_success_ms": (
                self.verified_success_ms - self.task_start_ms if self.verified_success_ms else 0
            ),
            "action_p50_ms": round(percentile(self.action_latencies_ms, 0.5), 1),
            "action_p95_ms": round(percentile(self.action_latencies_ms, 0.95), 1),
            "action_p99_ms": round(percentile(self.action_latencies_ms, 0.99), 1),
            "planner_calls": self.planner_calls,
            "vision_calls": self.vision_calls,
            "shortcut_calls": self.shortcut_calls,
            "actions_dispatched": self.actions_dispatched,
            "confirmations": self.confirmations,
        }
