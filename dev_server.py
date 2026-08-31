"""
Game Companion — 纯后端测试入口（无 GUI）
用于 WSL 开发调试，只启动 FastAPI + GameWatcher
"""

import sys
import os
import json
import asyncio
import logging
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("game-companion-dev")

from app.watcher import GameWatcher


# ── Mock 视觉分析函数（不调 API，用于测试） ────

async def mock_vision(image_data: bytes, question: str) -> str:
    """模拟视觉分析，返回假数据用于测试"""
    import random
    events = [
        '{"is_game": true, "game_name": "Minecraft", "event_type": "resource", "description": "左前方有煤矿", "confidence": 0.8}',
        '{"is_game": true, "game_name": "Minecraft", "event_type": "danger", "description": "血量见底了", "confidence": 0.9}',
        '{"is_game": true, "game_name": "Minecraft", "event_type": "progress", "description": "进入新洞穴", "confidence": 0.7}',
        '{"is_game": false, "game_name": null, "event_type": "general", "description": "", "confidence": 0}',
        '{"is_game": true, "game_name": "Balatro", "event_type": "opportunity", "description": "这局出同花能赢", "confidence": 0.85}',
    ]
    return random.choice(events)


async def main():
    watcher = GameWatcher(vision_fn=mock_vision)

    # 设置回调
    watcher.on_commentary(lambda e: logger.info(f"💬 [{e['type']}] {e['message']}"))
    watcher.on_status(lambda s: None)  # 静默

    logger.info("Starting GameWatcher in dev mode...")
    logger.info("Vision: MOCK (random events, no API calls)")

    await watcher.start(interval=3.0, mode="caster")

    # 运行 30 秒
    try:
        await asyncio.sleep(30)
    except KeyboardInterrupt:
        pass
    finally:
        await watcher.stop()
        logger.info(f"Stats: {json.dumps(watcher.stats, indent=2)}")


if __name__ == "__main__":
    asyncio.run(main())
