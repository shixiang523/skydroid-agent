"""Simulated phone device.

Implements the same contract an Android AccessibilityService bridge would:
snapshot() -> UIFrame, dispatch(action) -> ACK, and a takeover flag that models
the user grabbing the phone mid-task.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .models import Action, UIElement, UIFrame

SCREENS: dict[str, dict[str, Any]] = {
    "home": {
        "app": "Launcher",
        "elements": [
            UIElement("settings_icon", "button", "设置"),
            UIElement("wechat_icon", "button", "微信"),
            UIElement("camera_icon", "button", "相机"),
        ],
        "text": "主屏幕",
        "next": {},
    },
    "settings": {
        "app": "设置",
        "elements": [
            UIElement("net", "row", "网络和互联网"),
            UIElement("bluetooth", "row", "蓝牙"),
            UIElement("display", "row", "显示"),
        ],
        "text": "设置",
        "next": {"net": "network"},
    },
    "network": {
        "app": "网络和互联网",
        "elements": [
            UIElement("wifi", "row", "Wi-Fi"),
            UIElement("mobile", "row", "移动网络"),
            UIElement("airplane", "switch", "飞行模式"),
        ],
        "text": "网络和互联网",
        "next": {"wifi": "wifi"},
    },
    "wifi": {
        "app": "Wi-Fi",
        "elements": [
            UIElement("wifi_switch", "switch", "Wi-Fi 开关", value="关闭"),
            UIElement("home_5g", "row", "Home-5G"),
            UIElement("cafe", "row", "Cafe-Guest"),
        ],
        "text": "Wi-Fi 设置",
        "next": {},
    },
    "wifi_on": {
        "app": "Wi-Fi",
        "elements": [
            UIElement("wifi_switch", "switch", "Wi-Fi 开关", value="已开启"),
            UIElement("home_5g", "row", "Home-5G", value="已连接"),
            UIElement("cafe", "row", "Cafe-Guest"),
        ],
        "text": "Wi-Fi 设置 已开启",
        "next": {},
    },
    "wechat": {
        "app": "微信",
        "elements": [
            UIElement("msg_input", "edit", "消息输入框", editable=True),
            UIElement("send", "button", "发送"),
            UIElement("moments", "row", "朋友圈"),
        ],
        "text": "微信聊天",
        "next": {},
    },
}


@dataclass
class FakePhone:
    screen: str = "home"
    draft: str = ""
    sent: list[str] = field(default_factory=list)
    user_takeover: bool = False
    scroll_offset: int = 0
    dispatch_log: list[dict[str, Any]] = field(default_factory=list)

    def snapshot(self) -> UIFrame:
        s = SCREENS[self.screen]
        elements = [UIElement(**vars(el)) for el in s["elements"]]
        text = s["text"]
        if self.draft:
            text += " " + self.draft
        if self.sent:
            text += " 已发送: " + self.sent[-1]
        fingerprint = f"{self.screen}|{self.draft}|{','.join(self.sent[-1:])}|{self.scroll_offset}"
        return UIFrame(
            frame_id=0,
            captured_at_ms=int(time.time() * 1000),
            app=s["app"],
            width=1080,
            height=2400,
            elements=elements,
            screen_text=text,
            fingerprint=fingerprint,
        )

    def dispatch(self, action: Action) -> dict[str, Any]:
        self.dispatch_log.append(action.to_dict())
        if action.op == "open_app":
            mapping = {"设置": "settings", "微信": "wechat"}
            self.screen = mapping.get(action.app.strip(), "home")
            self.scroll_offset = 0
        elif action.op == "click":
            target = action.target or {}
            element_id = str(target.get("id", ""))
            nxt = SCREENS[self.screen]["next"].get(element_id)
            if nxt:
                self.screen = nxt
            elif element_id == "wifi_switch":
                self.screen = "wifi_on" if self.screen == "wifi" else "wifi"
            elif element_id == "send":
                if self.draft:
                    self.sent.append(self.draft)
                    self.draft = ""
        elif action.op == "type":
            self.draft += action.text
        elif action.op == "press" and action.key == "back":
            self.screen = "home"
        elif action.op in ("scroll", "swipe"):
            self.scroll_offset += 1 if action.direction == "down" else -1
        return {"ack": True, "screen": self.screen, "at_ms": int(time.time() * 1000)}

    def take_over(self) -> None:
        """Model the user physically grabbing the phone."""
        self.user_takeover = True
