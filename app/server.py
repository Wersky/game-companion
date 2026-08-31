"""
FastAPI 后端 — WebSocket 实时推送 + REST API
"""

import asyncio
import json
import time
import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from .watcher import GameWatcher

logger = logging.getLogger(__name__)

# 全局单例
watcher: Optional[GameWatcher] = None
main_app = None  # GameCompanionApp 引用（用于 autoplay）
connected_clients: list[WebSocket] = []

app = FastAPI(title="Game Companion", version="0.1.0")

# 静态文件
static_dir = Path(__file__).parent.parent / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


# ── 数据模型 ──────────────────────────────────

class StartRequest(BaseModel):
    interval: float = 2.0
    mode: str = "coach"     # coach, caster, comedy

class AskRequest(BaseModel):
    question: str

class StatusResponse(BaseModel):
    running: bool
    stats: dict
    mode: str


# ── WebSocket 管理 ────────────────────────────

@app.websocket("/ws/live")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    connected_clients.append(ws)
    logger.info(f"Client connected ({len(connected_clients)} total)")

    try:
        while True:
            # 接收客户端消息
            data = await ws.receive_text()
            msg = json.loads(data)
            cmd = msg.get("command", "")

            if cmd == "start" and watcher:
                await watcher.start(
                    interval=msg.get("interval", 2.0),
                    mode=msg.get("mode", "coach"),
                )
                await ws.send_json({"type": "status", "running": True})

            elif cmd == "stop" and watcher:
                await watcher.stop()
                await ws.send_json({"type": "status", "running": False})

            elif cmd == "ask" and watcher:
                question = msg.get("question", "")
                answer = await watcher.ask(question)
                await ws.send_json({"type": "answer", "message": answer})

            elif cmd == "mode" and watcher:
                watcher.commentary.set_mode(msg.get("mode", "coach"))
                await ws.send_json({"type": "status", "mode": watcher.commentary.mode})

            elif cmd == "stats" and watcher:
                await ws.send_json({
                    "type": "stats",
                    "data": watcher.stats,
                    "mode": watcher.commentary.mode,
                })

            elif cmd == "autoplay_start":
                print("[Server] AutoPlay start command received")
                if main_app and main_app.watcher:
                    # 先停掉自动观战，避免冲突
                    if main_app.watcher.is_running:
                        await main_app.watcher.stop()
                        print("[Server] Watcher stopped for AutoPlay")
                    from app.autoplay import AutoPlayEngine
                    main_app.autoplay = AutoPlayEngine(
                        vision_fn=main_app.watcher.vision._vision_fn,
                        brain_fn=main_app.watcher._brain_fn,
                    )
                    await main_app.autoplay.start("Balatro")
                    await ws.send_json({"type": "autoplay", "running": True})

            elif cmd == "autoplay_stop":
                if main_app and main_app.autoplay:
                    await main_app.autoplay.stop()
                    await ws.send_json({"type": "autoplay", "running": False})

    except WebSocketDisconnect:
        connected_clients.remove(ws)
        logger.info(f"Client disconnected ({len(connected_clients)} remaining)")
    except Exception as e:
        if ws in connected_clients:
            connected_clients.remove(ws)
        logger.error(f"WebSocket error: {e}")


# ── REST API ──────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index():
    """重定向到前端页面"""
    index_path = static_dir / "index.html"
    if index_path.exists():
        return index_path.read_text(encoding="utf-8")
    return "<h1>Game Companion</h1><p>Static files not found.</p>"


@app.get("/api/status")
async def get_status():
    if not watcher:
        return JSONResponse({"running": False, "stats": {}, "mode": "coach"})
    return JSONResponse({
        "running": watcher.is_running,
        "stats": watcher.stats,
        "mode": watcher.commentary.mode,
    })


@app.post("/api/start")
async def api_start(req: StartRequest):
    if watcher:
        await watcher.start(interval=req.interval, mode=req.mode)
        return {"running": True, "mode": req.mode}
    return {"running": False, "error": "Watcher not initialized"}


@app.post("/api/stop")
async def api_stop():
    if watcher:
        await watcher.stop()
    return {"running": False}


@app.post("/api/ask")
async def api_ask(req: AskRequest):
    if watcher:
        answer = await watcher.ask(req.question)
        return {"answer": answer}
    return {"answer": "观战未启动"}


# ── AutoPlay API ─────────────────────────────

@app.post("/api/autoplay/start")
async def api_autoplay_start():
    if main_app and main_app.watcher:
        from app.autoplay import AutoPlayEngine
        main_app.autoplay = AutoPlayEngine(
            vision_fn=main_app.watcher.vision._vision_fn,
            brain_fn=main_app.watcher._brain_fn,
        )
        await main_app.autoplay.start("Balatro")
        return {"running": True}
    return {"running": False, "error": "Watcher not ready"}


@app.post("/api/autoplay/stop")
async def api_autoplay_stop():
    if main_app and main_app.autoplay:
        await main_app.autoplay.stop()
        return {"running": False}
    return {"running": False}


@app.get("/api/autoplay/status")
async def api_autoplay_status():
    if main_app and main_app.autoplay:
        return {
            "running": main_app.autoplay._running,
            "actions": main_app.autoplay._action_count,
            "last_action": main_app.autoplay._last_action,
        }
    return {"running": False, "actions": 0, "last_action": ""}


# ── Memory API ───────────────────────────────

@app.post("/api/memory/delete")
async def api_memory_delete():
    """删除所有游戏记忆"""
    import shutil
    from pathlib import Path
    mem_dir = Path.home() / ".game-companion" / "memory"
    if mem_dir.exists():
        shutil.rmtree(mem_dir)
        print("[Server] All memory deleted")
        return {"deleted": True}
    return {"deleted": False, "message": "No memory found"}


# ── 推送辅助 ──────────────────────────────────

async def broadcast_commentary(event: dict):
    """向所有 WebSocket 客户端推送评论"""
    dead = []
    for ws in connected_clients:
        try:
            await ws.send_json({"type": "commentary", **event})
        except Exception:
            dead.append(ws)
    for ws in dead:
        if ws in connected_clients:
            connected_clients.remove(ws)


async def broadcast_status(stats: dict):
    """向所有客户端推送状态"""
    dead = []
    for ws in connected_clients:
        try:
            await ws.send_json({"type": "stats", "data": stats})
        except Exception:
            dead.append(ws)
    for ws in dead:
        if ws in connected_clients:
            connected_clients.remove(ws)
