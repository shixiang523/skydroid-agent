"""Latency benchmark with injected real-world model timings.

Uses the measured numbers from Opensky / Skydive public benchmarks so the
comparison reflects what would actually happen on-device:

  6B planner  ~ 420 ms per call (phone NPU, short JSON output)
  2B vision   ~1140 ms   (Qwen3-VL 2B, 7/7 hits)
  4B vision   ~2330 ms   (Qwen3-VL 4B)
  8B vision   ~4940 ms   (Qwen3-VL 8B)
  STT         ~ 267 ms   (local Whisper short-circuit)

Run: python benchmark.py
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from typing import Any, Optional

sys.path.insert(0, ".")

from skydroid.brain import Brain
from skydroid.decider import FastDecider
from skydroid.device import FakePhone
from skydroid.metrics import Metrics
from skydroid.perception import Perception
from skydroid.planner import ScriptStep, ScriptedPlanner, default_scripts
from skydroid.safety import SafetyGate

PLANNER_MS = 420
VISION_MS = {"2B": 1140, "4B": 2330, "8B": 4940}
STT_MS = 267


def sleep_ms(ms: float) -> None:
    if ms:
        time.sleep(ms / 1000.0)


class TimedPlanner(ScriptedPlanner):
    def __init__(self, delay_ms: int, **kwargs: Any):
        super().__init__(**kwargs)
        self.delay_ms = delay_ms

    def next_action(self, goal, frame, history):
        sleep_ms(self.delay_ms)
        return super().next_action(goal, frame, history)


@dataclass
class Scenario:
    name: str
    planner_ms: int
    vision_ms: int
    use_ui_tree: bool
    use_shortcut: bool


def run_scenario(scenario: Scenario, goal: str) -> dict[str, Any]:
    phone = FakePhone()
    perception = Perception(phone.snapshot)
    planner = TimedPlanner(delay_ms=scenario.planner_ms, scripts=default_scripts())
    metrics = Metrics()

    def vision(label: str, frame):
        sleep_ms(scenario.vision_ms)
        el = frame.find(label)
        if el and el.actionable:
            return {"kind": "accessibility_id", "id": el.id}
        return {"kind": "point", "x": 500, "y": 500}

    start = time.perf_counter()
    brain = Brain(
        perception=perception,
        device=phone,
        planner=planner,
        safety=SafetyGate(),
        decider=FastDecider(),
        confirm_callback=lambda a, d: True,
        metrics=metrics,
        vision_locator=vision if scenario.use_ui_tree else None,
    )
    events = list(brain.run(goal))
    wall_ms = (time.perf_counter() - start) * 1000

    report = metrics.report()
    report.update(
        {
            "scenario": scenario.name,
            "goal": goal,
            "wall_ms": round(wall_ms, 1),
            "events": len(events),
            "final_screen": phone.screen,
        }
    )
    return report


def main() -> None:
    scenarios = [
        Scenario("串行纯 8B（截图+8B视觉+8B规划）", 4940, VISION_MS["8B"], False, False),
        Scenario("串行纯 4B", 2330, VISION_MS["4B"], False, False),
        Scenario("串行纯 2B", 1140, VISION_MS["2B"], False, False),
        Scenario(
            "分层：UI树短路 + 2B视觉兜底 + 6B规划",
            PLANNER_MS, VISION_MS["2B"], True, True,
        ),
    ]

    goal = "帮我把 WiFi 打开"
    results = [run_scenario(s, goal) for s in scenarios]

    print("=" * 78)
    print(f"任务: {goal}  (注入真实模型延迟)")
    print("=" * 78)
    header = f"{'方案':<40} {'首动作':>10} {'完成':>10} {'调用次数':>10}"
    print(header)
    print("-" * 78)
    for r in results:
        name = r["scenario"]
        first = r["time_to_first_action_ms"]
        done = r["time_to_verified_success_ms"]
        calls = r["planner_calls"] + r["vision_calls"]
        print(f"{name:<40} {first:>8}ms {done:>8}ms {calls:>10}")

    print("\n分层方案详细数据:")
    layered = results[-1]
    print(json.dumps(layered, ensure_ascii=False, indent=2))

    baseline = results[0]["time_to_verified_success_ms"]
    layered_ms = layered["time_to_verified_success_ms"]
    if baseline and layered_ms:
        print(f"\n相对纯 8B 串行方案提速: {baseline / layered_ms:.1f}x")

    # Shortcut path timing (no planner, no vision)
    phone = FakePhone()
    perception = Perception(phone.snapshot)
    m = Metrics()
    brain = Brain(
        perception=perception, device=phone,
        planner=TimedPlanner(delay_ms=PLANNER_MS, scripts=default_scripts()),
        confirm_callback=lambda a, d: True, metrics=m,
    )
    t0 = time.perf_counter()
    list(brain.run("向下滚动"))
    shortcut_ms = (time.perf_counter() - t0) * 1000
    print(f"\n语音/命令短路 '向下滚动' 耗时 (含 STT {STT_MS}ms): {shortcut_ms + STT_MS:.0f}ms")
    print(f"规划器调用次数: {m.planner_calls}  (0 = 完全绕过模型)")


if __name__ == "__main__":
    main()
