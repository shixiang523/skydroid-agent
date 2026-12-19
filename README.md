# skydroid

本地手机 Agent 控制循环：6B 规划 + 2B 视觉 + UI 树短路。参考 OpenAI Skydive 的实时交互范式，但全部在设备端运行，屏幕和语音不出本机。

## 为什么不是"单一 6B 包办"

公开实测数据（Opensky / Skydive 社区盲测）：

| 路径 | 延迟 | 命中率 |
|---|---:|---:|
| 本地命令短路（scroll down） | 267 ms | — |
| Skydive 真身视觉首击 | 502 ms | — |
| Qwen3-VL 2B | 1.14 s | 7/7 |
| Qwen3-VL 4B | 2.33 s | 7/7 |
| Qwen3-VL 8B | 4.94 s | 7/7 |
| Gemma 3 4B | 1.58 s | 1/7 |

结论：**模型越大不等于越快、也不等于更准**。速度来自架构分层，不是参数量。

因此本项目的分工是：

- **UI 树短路** — 能读无障碍节点就绝不截图、绝不调模型。这是最大的加速杠杆。
- **本地命令短路** — `scroll down`、`go back`、`open X` 直接解析成动作，0 模型调用。
- **Fast Decider** — "这句话是不是对我说的""上一步完成了吗""计划过期了吗"走规则/极小模型，不进 6B。
- **6B Planner** — 只负责多步任务规划，按步输出，逐条流式执行。
- **2B Vision** — 仅在 UI 树读不出控件时兜底做视觉定位（Qwen3-VL 2B 是速度与精度双料冠军）。
- **安全闸门** — 独立于模型，R0-R4 风险分级，支付/删除/外发必须确认，密码字段直接排除。

## 本机演示

```bash
cd skydroid
python demo.py       # 端到端演示：WiFi 开关、发消息确认、滚动短路、用户接管
python benchmark.py  # 注入真实模型延迟的对比基准
```

`demo.py` 用 `FakePhone` 模拟手机，不需要真机、不需要下载模型、不需要联网。`benchmark.py` 注入公开实测延迟，输出四种方案的端到端对比。

当前基准结果（4 步任务"打开 WiFi"）：

| 方案 | 首动作 | 完成 | 提速 |
|---|---:|---:|---:|
| 串行纯 8B | 4.94 s | 24.7 s | 1x |
| 串行纯 4B | 2.33 s | 11.7 s | 2.1x |
| 串行纯 2B | 1.14 s | 5.7 s | 4.3x |
| **分层（本方案）** | **0.42 s** | **2.1 s** | **11.8x** |

## 代码结构

```
skydroid/
  models.py      # UIFrame / UIElement / Action / AgentEvent 数据契约
  actions.py     # 受限动作 DSL、白名单、坐标校验、target 解析
  safety.py      # R0-R4 风险分级、两阶段安全闸门、密码字段排除
  shortcuts.py   # 本地命令短路（最大加速杠杆）
  perception.py  # 有界帧队列、按指纹变化检测、帧版本
  decider.py     # Fast Decider：意图/完成/过期/风险判断
  planner.py     # ScriptedPlanner（demo）+ LocalModelPlanner（Ollama 6B）
  device.py      # FakePhone 模拟设备 + 用户接管
  metrics.py     # 首反馈/首动作/验证成功 + p50/p95/p99
  brain.py       # 控制循环：session counter、竞态防护、流式执行
```

## 核心设计要点

1. **逐条流式执行** — Planner 每产出一条完整动作就校验、过闸门、派发，不等整段计划。
2. **派发前重查屏幕** — 规划期间界面若变化，丢弃该动作重新规划，避免点错。
3. **ACK ≠ 成功** — 派发后强制重新观察，由 Fast Decider 验证界面确实发生了预期变化。
4. **Session counter** — 用户喊停或物理接管时递增 session id，所有在途结果醒来后二次检查，旧帧/旧结果直接丢弃。
5. **用户接管** — 触摸/按键/语音 stop 都能让出控制权，且取消后不会有"人已抢回、AI 上一秒的点击才落下"的鬼畜。

## 安卓真机接入

见 [ANDROID.md](ANDROID.md)。

## 免责声明

本项目用于本地自动化与无障碍辅助研究。自动操作第三方 App 需遵守其服务条款；涉及支付、删除、凭据的操作默认必须人工确认。不要用它绕过任何应用的验证机制。
