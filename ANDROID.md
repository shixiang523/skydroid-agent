# 安卓真机接入指南

目标：把 `Brain` 的 Python 控制循环接到你的安卓手机上。整条链路本地运行，屏幕和语音不出设备。

## 架构

```
┌───────────────────── 手机（Android）─────────────────────┐
│                                                          │
│  AccessibilityService                                    │
│    ├─ 读 UI 树 → UIFrame（节点 id / role / name / bounds）│
│    ├─ 执行动作 → click / type / swipe / press back        │
│    └─ 监听用户触摸 → user_takeover 信号                   │
│                                                          │
│  WebSocket 客户端  ←→  Python brain（127.0.0.1:8765）    │
│                                                          │
│  本地推理（NPU）                                          │
│    ├─ FluidVoice / Whisper  → 语音转文字（~100ms 起）    │
│    ├─ Qwen3-VL 2B 或 Sico-GUI 2B → 视觉兜底定位          │
│    └─ 6B 文本模型 → 多步规划（Ollama / LiteRT）           │
└──────────────────────────────────────────────────────────┘
```

## 步骤 1：启用无障碍服务

写一个 `AccessibilityService`，核心是实现 `onAccessibilityEvent` 抓取当前窗口节点树：

```kotlin
class SkydroidService : AccessibilityService() {

    override fun onAccessibilityEvent(event: AccessibilityEvent) {
        val root = rootInActiveWindow ?: return
        val frame = serializeTree(root)
        wsClient.send(frame)   // 发给 Python brain
    }

    private fun serializeTree(node: AccessibilityNodeInfo): UIFrame {
        val elements = mutableListOf<UIElement>()
        walk(node) { n ->
            if (n.isClickable || n.isEditable || n.isCheckable) {
                val r = Rect(); n.getBoundsInScreen(r)
                elements += UIElement(
                    id = n.viewIdResourceName ?: "${n.className}@${r.left},${r.top}",
                    role = n.className.toString(),
                    name = n.text?.toString() ?: n.contentDescription?.toString() ?: "",
                    value = if (n.isEditable) n.text?.toString() ?: "" else "",
                    bounds = listOf(r.left, r.top, r.right, r.bottom),
                    actionable = n.isEnabled,
                    password = n.isPassword,
                    editable = n.isEditable,
                )
            }
        }
        return UIFrame(app = root.packageName ?: "", elements = elements, ...)
    }

    override fun onInterrupt() {}

    // 用户触摸屏幕时立刻通知 brain 让出控制
    override fun onGesture(event: AccessibilityGestureEvent): Boolean {
        wsClient.sendTakeover()
        return super.onGesture(event)
    }
}
```

在 `res/xml/accessibility_service_config.xml` 声明：

```xml
<accessibility-service
    android:accessibilityEventTypes="typeAllMask"
    android:accessibilityFlags="flagReportViewIds|flagRetrieveInteractiveWindows"
    android:canRetrieveWindowContent="true"
    android:canPerformGestures="true" />
```

> 注意：无障碍权限极其敏感，只在你自己的设备上开启，且不要把这个权限交给不可信的应用。

## 步骤 2：动作执行器

Android 侧收到动作 JSON 后映射到系统 API：

| 动作 op | Android 实现 |
|---|---|
| `click` (accessibility_id) | `node.performAction(ACTION_CLICK)`，执行前按 id 重新查节点并校验仍在屏幕上 |
| `click` (point) | `dispatchGesture`（归一化坐标 × 屏幕宽高）|
| `type` | `ACTION_SET_TEXT`（editable 节点）或 `INPUT_TEXT` |
| `press` back / home | `performGlobalAction(GLOBAL_ACTION_BACK / HOME)` |
| `scroll` | `dispatchGesture` 画一条 swipe 路径 |
| `open_app` | `PackageManager.getLaunchIntentForPackage` 或语音指定的应用名映射 |
| `done` | 无操作，仅结束会话 |

**关键**：`click` 前必须重新查询节点 id 是否仍存在、仍可点击、仍属于预期窗口。这与 Python 侧 `resolve_target` 的校验是同一条纪律。

## 步骤 3：桥接 Python brain

Android 侧连 `ws://127.0.0.1:8765/v1/session`（同一 WiFi 下把 127.0.0.1 换成电脑 IP，或用 USB 反向端口转发 `adb reverse tcp:8765 tcp:8765`）。

Python 侧替换 `device.py` 的 `FakePhone`，实现一个 `AndroidDevice`：

```python
class AndroidDevice:
    def snapshot(self) -> UIFrame:
        return self.ws.recv_frame()      # 最新帧

    def dispatch(self, action: Action) -> dict:
        self.ws.send(action.to_dict())
        return self.ws.recv_ack()        # {"ack": true, "screen": ...}

    @property
    def user_takeover(self) -> bool:
        return self.ws.takeover_flag
```

其余（`Brain`、`SafetyGate`、`FastDecider`、`shortcuts`）完全不用改——这正是把控制层和平台层解耦的好处。

## 步骤 4：本地模型

| 用途 | 推荐模型 | 运行方式 | 备注 |
|---|---|---|---|
| 视觉定位 | Qwen3-VL **2B** 或 Sico-GUI 2B | Ollama / LiteRT / NPU | 2B 是速度+精度双料冠军；Sico-GUI 四档 0.8/2/4/9B，MIT 许可 |
| 多步规划 | 6B 文本模型（Qwen3 6B 一类） | Ollama / llama.cpp | 只在需要规划时调用，绝不进 fast decider |
| 语音 | FluidVoice 或 Whisper tiny | 本地 | 支持端点检测，边说边执行 |

`LocalModelPlanner` 默认连 Ollama `http://127.0.0.1:11434`，模型名 `qwen3:6b`。在手机上跑 Ollama 需要 root 或用 termux + 兼容层；更实际的方案是用 LiteRT 加载量化模型。

## 步骤 5：验证清单

发布前必须逐项验证：

- [ ] "向下滚动" 不产生任何截图和模型调用（看 `metrics.shortcut_calls`、`vision_calls`）
- [ ] 派发前界面变化时动作被丢弃（`replan` 事件）
- [ ] 用户触摸后，在途旧动作不会落下（session counter 生效）
- [ ] 密码字段永不接收 `type` 动作（安全闸门拒绝）
- [ ] 发送消息/支付/删除必须确认且可取消
- [ ] 记录 p50/p95/p99，而不是只看平均值

## 实测参考基线

- 本地命令短路：267 ms
- 视觉定位 2B：1.14 s（7/7）
- 规划器 6B（手机 NPU，短 JSON）：约 420 ms/次
- 分层方案 4 步任务端到端：约 2.1 s（对比纯 8B 串行 24.7 s）

## 产品化建议（open-core）

- 免费核心：控制循环、动作 DSL、安全闸门、本地短路——这是你的开源获客部分。
- 付费云托管：多设备同步、任务回放/审计、远程 MCP 接入、模型托管。这与你 agentci 的 open-core 路线一致。
