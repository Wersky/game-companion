# AI Game Companion — 架构设计

## 概述
一个 Windows 桌面应用：AI 实时观战伙伴。悬浮在游戏旁边，截屏 → AI分析 → 文字+语音反馈。支持 Minecraft、小丑牌等任意 PC 游戏。

## 技术选型

| 层 | 技术 | 理由 |
|---|---|---|
| 桌面窗口 | pywebview | 轻量（无 Electron 臃肿），原生 Windows 窗口装 HTML/CSS |
| 后端 | FastAPI + WebSocket | 高性能异步，SSE 推送分析结果 |
| 截屏 | PowerShell + Python mss | 全屏或窗口捕获，<100ms |
| 视觉分析 | 现有 vision_analyze (qwen3-vl-plus) | 已配置，中文理解好 |
| TTS | edge-tts (zh-CN-XiaoxiaoNeural) | 免费，神经网络语音，自然 |
| 前端 | 原生 HTML/CSS/JS (无框架) | 零依赖，Linear 风格暗色 |
| 打包 | PyInstaller | 单 exe 分发 |

## 为什么不用 Electron
- Electron 包体积 200MB+，pywebview 用系统自带 WebView2，本体 <5MB
- 用户已经装过 WebView2（Windows 11 自带）
- Python 后端和 Hermes 生态天然集成

## 系统架构

```
┌──────────────────────────────────────────────────┐
│                   pywebview 窗口                   │
│  ┌────────────────────────────────────────────┐  │
│  │           HTML/CSS/JS 前端                  │  │
│  │  - 可折叠迷你面板（默认右下角悬浮）            │  │
│  │  - 评论气泡流（最新在上）                     │  │
│  │  - 输入框（打字问 AI）                       │  │
│  │  - 设置面板（频率/语音/游戏类型）              │  │
│  └────────────────────────────────────────────┘  │
│                     ↕ WebSocket                  │
│  ┌────────────────────────────────────────────┐  │
│  │              FastAPI 后端                    │  │
│  │                                             │  │
│  │  GameWatcher（核心调度）                      │  │
│  │  ├─ CaptureEngine  截屏服务                  │  │
│  │  ├─ VisionEngine   视觉分析                  │  │
│  │  ├─ CommentaryEngine 评论生成                │  │
│  │  └─ TTSEngine      语音播报                  │  │
│  └────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────┘
```

## 核心模块

### 1. CaptureEngine — 截屏
- PowerShell 全屏截图（已验证可行，~400KB/张，1707×1067）
- 可选：窗口模式（找游戏窗口 ProcessName，只截游戏区域）
- 压缩：分析前 resize 到 ~1024px 宽以减少 tokens

### 2. VisionEngine — 视觉分析
- 调用现有 vision_analyze
- 系统提示注入游戏知识（MC 合成表、小丑牌规则等）
- 返回结构化 JSON：{is_game, game_name, event_type, commentary, confidence}

### 3. CommentaryEngine — 评论决策
- **核心创新**：不是每帧都说话，而是事件驱动
- 状态跟踪：比较相邻帧，检测变化
  - 场景切换（新区域/新菜单）→ "进入新区域了"
  - 血量变化（HP 骤降）→ "注意血量！"
  - 新物品出现 → "左边有钻石"
  - 战斗开始 → BOSS 战提示
- 防重复：60 秒内不重复同类提示
- 模式切换：
  - "教练模式"：只在关键时刻说话
  - "解说模式"：频繁播报，像体育解说
  - "吐槽模式"：幽默风格

### 4. TTSEngine — 语音
- edge-tts → ffmpeg 转 PCM → PowerShell 播放
- 文本队列：避免多个 TTS 同时播放
- 中断机制：新评论打断旧播报（重大问题优先）

## 前端 UI 设计（Linear 风格）

### 配色
```
--bg-primary:    #08090a    最深底色
--bg-panel:      #0f1011    面板
--bg-surface:    #191a1b    卡片
--text-primary:  #f7f8f8    主文字
--text-secondary:#d0d6e0    副文字
--text-muted:    #8a8f98    弱化文字
--accent:        #5e6ad2    Linear 紫
--accent-hover:  #7170ff    悬停
--border:        rgba(255,255,255,0.08)
```

### 布局
- 默认：300×500px 纵向面板，右下角悬浮，始终置顶
- 可折叠成 50×50px 圆形按钮（只显示状态灯）
- 展开时：顶部标题栏、中间评论流、底部输入框
- 评论气泡：左侧 AI 头像 + 文字，带时间戳
- 状态灯：绿色=观战中，黄色=分析中，灰色=暂停

### 交互
- 拖拽移动窗口
- 滚轮缩放
- 快捷键：Ctrl+Shift+G 切换显示/隐藏
- 输入框支持 @游戏名 切换游戏模式

## API 设计

```
GET  /api/status          → {watching, game, fps, last_commentary}
POST /api/start           → 开始观战 {game, mode, frequency}
POST /api/stop            → 停止
POST /api/chat            → 主动问 AI {message}
WS   /ws/live             → 实时推送评论 {type, text, timestamp}
GET  /api/settings        → 当前设置
POST /api/settings        → 更新设置
```

## 项目结构

```
D:/hermes agent/game-companion/
├── main.py                  # 入口：启动 FastAPI + pywebview
├── app/
│   ├── __init__.py
│   ├── server.py            # FastAPI + WebSocket
│   ├── watcher.py           # GameWatcher 主调度器
│   ├── capture.py           # CaptureEngine
│   ├── vision.py            # VisionEngine (调 Hermes vision)
│   ├── commentary.py        # CommentaryEngine (状态跟踪+防重复)
│   └── tts.py               # TTSEngine
├── static/
│   ├── index.html           # 前端主页面
│   ├── styles.css           # Linear 暗色风格
│   └── app.js               # 前端逻辑 + WebSocket
├── assets/
│   └── icon.png             # 应用图标
├── requirements.txt
└── README.md
```

## 里程碑

| 阶段 | 内容 | 预估 |
|------|------|------|
| M1 | 项目骨架 + 截屏 + TTS 引擎 | 已基本完成 |
| M2 | FastAPI 后端 + WebSocket | 2h |
| M3 | CommentaryEngine（智能决策） | 3h |
| M4 | 前端 UI（Linear 风格） | 3h |
| M5 | pywebview 集成 + 窗口管理 | 1h |
| M6 | 测试 + README | 1h |

## 待决定的问题

1. **窗口形态**：始终悬浮的侧边面板，还是像游戏内 HUD 的半透明浮层？
2. **语音还是文字为主**：TTS 播报 + 文字气泡，还是纯语音？
3. **交互方式**：打字输入还是语音唤醒（"嘿 AI"）？
4. **启动方式**：双击 exe 还是 Hermes CLI 子命令（`hermes game-watch`）？
