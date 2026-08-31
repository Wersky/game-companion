"""
Game Companion — 主入口
启动 FastAPI 后端 + pywebview 桌面窗口
"""

import sys
import os
import json
import asyncio
import logging
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("game-companion")

# ── 配置 ──────────────────────────────────────

CONFIG_DIR = Path.home() / ".game-companion"
CONFIG_FILE = CONFIG_DIR / "config.json"

DEFAULT_CONFIG = {
    # ── 视觉 AI（看图说话）──
    "vision": {
        "provider": "dashscope",  # dashscope / openai / custom
        "dashscope": {"api_key": "", "model": "qwen3-vl-plus", "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1"},
        "openai": {"api_key": "", "model": "gpt-4o", "api_base": "https://api.openai.com/v1"},
        "custom": {"api_key": "", "model": "", "api_base": ""},
    },
    # ── 策略 AI（深度分析）──
    "brain": {
        "provider": "deepseek",  # deepseek / openai / custom
        "deepseek": {"api_key": "", "model": "deepseek-chat", "api_base": "https://api.deepseek.com"},
        "openai": {"api_key": "", "model": "gpt-4o", "api_base": "https://api.openai.com/v1"},
        "custom": {"api_key": "", "model": "", "api_base": ""},
    },
    # ── 语音合成 TTS ──
    "tts": {
        "provider": "edge",  # edge / openai
        "edge": {"voice": "xiaoxiao"},
        "openai": {"api_key": "", "model": "tts-1", "voice": "alloy"},
    },
    # ── 语音识别 STT ──
    "stt": {
        "provider": "dashscope",  # dashscope / google
        "dashscope": {"api_key": ""},
    },
    # ── 界面 ──
    "window_width": 340,
    "window_height": 520,
    "window_x": None,
    "window_y": None,
    "always_on_top": True,
    "frameless": True,
}


def load_config():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE) as f:
            return {**DEFAULT_CONFIG, **json.load(f)}
    cfg = dict(DEFAULT_CONFIG)
    save_config(cfg)
    return cfg


def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(cfg, f, indent=2)


# ── API 函数工厂 ───────────────────────────────

def _make_api_fn(api_base: str, api_key: str, model: str, enable_search: bool = False):
    """创建通用 API 调用函数"""
    import aiohttp
    import base64

    endpoint = f"{api_base.rstrip('/')}/chat/completions"

    async def call(messages: list, max_tokens: int = 300, temperature: float = 0.7, search: bool = None) -> str:
        if search is None:
            search = enable_search
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if search:
            payload["web_search"] = {"enable": True}
        async with aiohttp.ClientSession() as session:
            async with session.post(endpoint, json=payload, headers=headers, timeout=60) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise RuntimeError(f"API error {resp.status}: {text[:200]}")
                data = await resp.json()
                return data["choices"][0]["message"]["content"]

    return call


def create_vision_fn(config: dict):
    """视觉：多 provider 支持"""
    vcfg = config.get("vision", {})
    provider = vcfg.get("provider", "dashscope")
    pcfg = vcfg.get(provider, {})
    api = _make_api_fn(pcfg.get("api_base"), pcfg.get("api_key"), pcfg.get("model"))
    return _make_vision_analyze(api)


def create_brain_fn(config: dict):
    """策略：多 provider 支持"""
    bcfg = config.get("brain", {})
    provider = bcfg.get("provider", "deepseek")
    pcfg = bcfg.get(provider, {})
    api = _make_api_fn(pcfg.get("api_base"), pcfg.get("api_key"), pcfg.get("model"), enable_search=True)

    async def analyze(situation: str, game_name: str) -> str:
        # 注入游戏攻略知识
        from app.knowledge import get_knowledge_for_prompt
        extra = get_knowledge_for_prompt(game_name)
        system = BRAIN_SYSTEM_PROMPT.format(game_name=game_name) + extra
        return await api([
            {"role": "system", "content": system},
            {"role": "user", "content": f"当前画面描述：{situation}\n\n请给出策略建议（15-30字中文）："},
        ], max_tokens=150, temperature=0.8)

    return analyze


def _make_vision_analyze(api):
    import base64
    async def analyze(image_data: bytes, question: str) -> str:
        img_b64 = base64.b64encode(image_data).decode()
        return await api([
            {"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
                {"type": "text", "text": question},
            ]},
        ], max_tokens=200, temperature=0.3)
    return analyze


BRAIN_SYSTEM_PROMPT = """你是一个资深{game_name}玩家，担任游戏教练。
根据画面描述和攻略知识给出简短有用的策略建议。

要求：
- 15-30字中文，口语化
- 给出可操作的具体建议，不要描述画面
- 像朋友在旁边提醒你一样说话
- 如果知识库中没有相关信息，在15字内诚实说"这个我不太确定"
- 禁止编造数值和效果，只能使用知识库中的准确数据
"""


# ── 应用工厂 ───────────────────────────────────

class GameCompanionApp:
    """应用主控"""

    def __init__(self):
        self.config = load_config()
        self.watcher = None
        self.server_thread = None
        self.loop = None
        self.port = 18720

    def setup_watcher(self):
        """初始化 GameWatcher"""
        from app.watcher import GameWatcher

        vision_fn = create_vision_fn(self.config)
        brain_fn = create_brain_fn(self.config)
        self.watcher = GameWatcher(vision_fn=vision_fn, brain_fn=brain_fn)

        # 回调：评论 → 推送到 WebSocket
        def on_commentary(event):
            from app.server import broadcast_commentary
            if self.loop and self.loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    broadcast_commentary(event), self.loop
                )

        def on_status(stats):
            from app.server import broadcast_status
            if self.loop and self.loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    broadcast_status(stats), self.loop
                )

        self.watcher.on_commentary(on_commentary)
        self.watcher.on_status(on_status)

        # 注入到 server 模块
        import app.server as server_mod
        server_mod.watcher = self.watcher
        server_mod.main_app = self

        # AutoPlay 引擎
        self.autoplay = None

        logger.info("GameWatcher initialized")

    def _start_voice_input(self):
        """启动 PTT 语音输入"""
        print("[Main] Starting voice input...")
        try:
            from app.voice_input import VoiceInput
            print("[Main] VoiceInput imported OK")
            self.voice_input = VoiceInput()
            print("[Main] VoiceInput instance created")

            async def on_voice(text: str):
                if self.watcher:
                    print(f"[Main] Voice: {text}")
                    answer = await self.watcher.ask(text)
                    print(f"[Main] Answer: {answer[:50] if answer else 'EMPTY'}")
                    if answer:
                        await self.watcher.tts.speak(answer)
                        print("[Main] TTS speak called")
                    else:
                        print("[Main] No answer from AI")
                else:
                    print("[Main] No watcher!")

            self.voice_input.start(on_voice, self.config, self.loop)
            print("[Main] Voice input started")
        except Exception as e:
            import traceback
            print(f"[Main] Voice input FAILED: {e}")
            traceback.print_exc()
            self.voice_input = None

    def run_server(self):
        """在后台线程运行 FastAPI"""
        import uvicorn
        from app.server import app as fastapi_app

        # 创建新 event loop
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

        config = uvicorn.Config(
            fastapi_app,
            host="127.0.0.1",
            port=self.port,
            log_level="warning",
        )
        server = uvicorn.Server(config)

        logger.info(f"Server starting on http://127.0.0.1:{self.port}")
        self.loop.run_until_complete(server.serve())

    def start_server(self):
        self.server_thread = threading.Thread(target=self.run_server, daemon=True)
        self.server_thread.start()
        import time
        time.sleep(1.5)
        logger.info("Server ready")

    def run_gui(self):
        """启动 pywebview 窗口"""
        import webview
        import tkinter as tk

        # 计算窗口位置
        root_temp = tk.Tk()
        screen_w = root_temp.winfo_screenwidth()
        screen_h = root_temp.winfo_screenheight()
        root_temp.destroy()

        w = self.config.get("window_width", 340)
        h = self.config.get("window_height", 520)
        x = self.config.get("window_x") or (screen_w - w - 20)
        y = self.config.get("window_y") or (screen_h - h - 60)

        window = webview.create_window(
            title="Game Companion",
            url=f"http://127.0.0.1:{self.port}",
            width=w, height=h,
            x=x, y=y,
            frameless=self.config.get("frameless", True),
            on_top=self.config.get("always_on_top", True),
            resizable=True,
            easy_drag=True,
            background_color="#08090a",
        )

        # 暴露 Python API 给前端
        class Api:
            def minimize(self):
                if window:
                    window.minimize()

            def toggle(self):
                if window:
                    if window.hidden:
                        window.show()
                    else:
                        window.hide()

            def close(self):
                if window:
                    window.destroy()

        webview.start(debug=False)


def main():
    config = load_config()

    # 检查是否配置了 API keys
    vcfg = config.get("vision", {})
    bcfg = config.get("brain", {})
    vkey = vcfg.get(vcfg.get("provider", "dashscope"), {}).get("api_key", "")
    bkey = bcfg.get(bcfg.get("provider", "deepseek"), {}).get("api_key", "")
    if not vkey and not bkey:
        print("⚠ 未配置 API Key")
        print(f"请编辑 {CONFIG_FILE}")
        print("  vision.{provider}.api_key — 视觉 AI（如 DashScope 千问）")
        print("  brain.{provider}.api_key  — 策略 AI（如 DeepSeek）")

    app = GameCompanionApp()
    app.setup_watcher()
    app.start_server()

    # 在主事件循环里启动 TTS 消费
    asyncio.run_coroutine_threadsafe(app.watcher.tts.start(), app.loop)
    print("[Main] TTS consumer started")

    # 服务器启动后再开语音输入（需要主循环）
    app._start_voice_input()

    # 检查是否可启动 GUI（需要 Windows 桌面环境）
    has_gui = False
    try:
        import webview
        import os as _os
        # WSL 无 DISPLAY 环境变量 → 无法启动 GUI
        if _os.name == "nt" or _os.environ.get("DISPLAY"):
            has_gui = True
    except ImportError:
        pass

    if has_gui:
        try:
            logger.info("Launching desktop window...")
            app.run_gui()
        except Exception as e:
            logger.warning(f"GUI failed: {e}")
            has_gui = False

    if not has_gui:
        logger.info("Running in headless mode (no GUI available)")
        logger.info(f"Open http://127.0.0.1:{app.port} in browser")
        try:
            while True:
                import time
                time.sleep(1)
        except KeyboardInterrupt:
            logger.info("Shutting down...")


if __name__ == "__main__":
    main()
