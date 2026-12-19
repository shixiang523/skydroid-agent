"""End-to-end local demo. No phone, no model download, no network required.

Run:  python demo.py
"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, ".")

from skydroid import __version__
from skydroid.brain import Brain
from skydroid.decider import FastDecider
from skydroid.device import FakePhone
from skydroid.metrics import Metrics
from skydroid.perception import Perception
from skydroid.planner import ScriptedPlanner, default_scripts
from skydroid.safety import SafetyGate


def build(auto_confirm: bool = True) -> Brain:
    phone = FakePhone()
    perception = Perception(phone.snapshot)
    planner = ScriptedPlanner(scripts=default_scripts())
    metrics = Metrics()
    brain = Brain(
        perception=perception,
        device=phone,
        planner=planner,
        safety=SafetyGate(),
        decider=FastDecider(),
        metrics=metrics,
        confirm_callback=(lambda action, decision: True) if auto_confirm else None,
    )
    brain.phone = phone
    brain.planner_ref = planner
    return brain


def run_task(brain: Brain, goal: str) -> None:
    print(f"\n{'=' * 68}\n目标: {goal}\n{'=' * 68}")
    for event in brain.run(goal):
        line = f"[{event.type:>12}] {event.payload.get('text', '')}"
        if event.payload.get("safety"):
            line += f"  风险={event.payload['safety']['risk']}"
        if event.payload.get("latency_ms") is not None:
            line += f"  ({event.payload['latency_ms']:.1f} ms)"
        print(line)
    report = brain.metrics.report()
    print("\n性能报告:")
    print(json.dumps(report, ensure_ascii=False, indent=2))


def main() -> None:
    print(f"skydroid v{__version__} — 本地控制循环演示")

    brain = build()
    brain.planner_ref.reset()
    run_task(brain, "帮我把 WiFi 打开")

    brain2 = build()
    brain2.planner_ref.reset()
    run_task(brain2, "给妈妈发消息说晚点回")

    brain3 = build()
    run_task(brain3, "向下滚动")
    print(f"\n短路路径规划器调用次数: {brain3.metrics.planner_calls}")

    print("\n--- 用户接管演示 ---")
    brain4 = build()
    events = list(brain4.run("帮我把 WiFi 打开"))
    # simulate the user grabbing the phone on the next task
    brain4.cancel()
    print("取消后会话 id:", brain4.session_id, "状态:", brain4.state.value)
    print("事件数:", len(events))


if __name__ == "__main__":
    main()
