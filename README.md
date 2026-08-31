# Game Companion

> AI 游戏观战伙伴 — 实时截屏分析，语音播报，甚至替你托管操作。

一个 Windows 桌面应用。悬浮在游戏旁边，AI 自动观战、开口解说、听懂你的语音指令；进阶模式下，它会自己学会游戏界面并**自动帮你操作**。支持 Minecraft、Balatro（小丑牌）等任意 PC 游戏。

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

---

## 特性

- 🎮 **自动观战** — 实时截屏 → AI 视觉分析 → 事件驱动评论（带冷却与防重复，只在需要时开口）
- 🗣️ **语音播报** — edge-tts 神经网络语音（zh-CN-XiaoxiaoNeural），自然流畅
- 🎙️ **PTT 语音指挥** — 按住 `~` 说话，AI 听懂并执行（DashScope Paraformer）
- 🤖 **AI 托管（AutoPlay v5）** — 从零探索学习游戏 UI，自动决策并操作（详见下方设计）
- 🧠 **持久记忆** — 跨对局记住按钮位置、历史胜率、高胜率操作
- 🎨 **Linear 风格暗色 UI** — 340×520px 悬浮面板，始终置顶，可折叠
- 📊 **三种观战模式** — 教练（少言）/ 解说（多言）/ 吐槽（幽默）

## 架构

**眼 → 脑 → 嘴** 三模型分工：

```
qwen3-vl-plus (眼)  →  DeepSeek (脑)  →  edge-tts (嘴)
   识图、标注UI元素       策略决策            中文语音播报
```

| 层 | 技术 | 说明 |
|---|---|---|
| 桌面窗口 | pywebview | 轻量，原生 Windows 窗口承载 HTML/CSS，无 Electron 臃肿 |
| 后端 | FastAPI + WebSocket | 异步高性能，实时推送分析结果 |
| 截屏 | mss + PowerShell 双后端 | 全屏/窗口捕获，<100ms |
| 视觉 | qwen3-vl-plus (DashScope) | 输出 UI 元素 label + role + 坐标 |
| 决策 | DeepSeek (deepseek-chat) | 联网搜索 + 策略判断 |
| TTS | edge-tts | 免费神经网络语音 |
| STT | DashScope Paraformer | PTT 实时语音识别 |
| 前端 | 原生 HTML/CSS/JS | 零依赖，Linear 风格 |

## 安装

### 方式一：exe 直接运行

> ⏳ 独立 exe 打包中，即将发布到 Releases

### 方式二：源码运行

```bash
git clone https://github.com/Wersky/game-companion.git
cd game-companion
pip install -r requirements.txt
python main.py
```

> 需自备 API Key（视觉：DashScope；决策：DeepSeek；语音识别：DashScope）。

## 配置

首次启动会在 `~/.game-companion/config.json` 生成配置，参考 [`config.example.json`](config.example.json)：

```json
{
  "api_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
  "api_key": "sk-your-api-key-here",
  "vision_model": "qwen3-vl-plus",
  "vision_provider": "openai",
  "tts_voice": "xiaoxiao",
  "window_width": 340,
  "window_height": 520,
  "always_on_top": true,
  "frameless": true
}
```

## 使用

1. 启动后窗口悬浮在游戏旁，AI 开始自动观战播报
2. 按住 `~` 说话下指令（例：「下一回合怎么打」），松开或停顿 3 秒结束
3. 切换观战模式：教练 / 解说 / 吐槽
4. 托管模式下 AI 自动操作（见下）

## AI 托管设计（AutoPlay v5）

托管引擎经历四代演进，最终采用**知识图谱驱动**架构，全程 AI 决策、零硬编码：

```
截屏 → qwen 识图（标注 button/selectable/label）→ 知识图谱
     → 决策（DeepSeek 只看可操作元素）→ pyautogui 点击 → 变化检测 → 学习
```

- **探索模式**：首次进入某个场景时，系统性尝试每个按钮，建立场景 → 元素 → 角色地图
- **策略模式**：知识充足后自动切换，只把可操作元素交给 AI 决策，标签自动跳过
- **假按钮黑名单**：点击后画面无变化 → 标记无效并冷却 30 秒（不永久封禁，防误杀新解锁按钮）
- **经验库**：记录状态 → 动作 → 结果，统计历史胜率指导后续决策（简化版强化学习）
- **性能**：640px 截图 + 异步学习 + 画面变化检测，单步决策 3-5 秒

详细设计见 [ARCHITECTURE.md](ARCHITECTURE.md)。

## 项目结构

```
game-companion/
├── main.py              # 入口
├── app/
│   ├── capture.py       # 截屏引擎（mss + PowerShell 双后端）
│   ├── vision.py        # 视觉分析（qwen3-vl-plus）
│   ├── commentary.py    # 评论引擎（事件驱动 + 冷却）
│   ├── tts.py           # 语音播报（edge-tts）
│   ├── voice_input.py   # PTT 语音输入（Paraformer）
│   ├── autoplay.py      # AutoPlay 托管引擎 v5
│   ├── knowledge_graph.py  # 场景知识图谱
│   ├── memory.py        # 游戏记忆（按钮位置持久化）
│   ├── run_tracker.py   # 对局追踪 + 经验数据库
│   ├── game_detect.py   # 游戏检测（进程 + 前窗聚焦）
│   ├── watcher.py       # 观战主调度器
│   └── server.py        # FastAPI + WebSocket
├── static/              # 前端（HTML/CSS/JS）
├── game_knowledge/      # 已验证的游戏规则知识库
└── requirements.txt
```

## 免责声明

- 本项目**仅供学习交流**，请自备各服务商 API Key，调用费用自理
- 托管模式会模拟鼠标键盘操作，请勿在**联网对战游戏**中使用（可能违反游戏条款）
- 使用本项目造成的一切后果由使用者自行承担

## License

[MIT](LICENSE) © 2026 Wersky
