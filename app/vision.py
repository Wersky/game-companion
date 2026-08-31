"""
视觉分析引擎 v4 — 纯文本描述，给大脑做输入
"""

import logging
import time
from pathlib import Path
from typing import Dict, Any

logger = logging.getLogger(__name__)
DEBUG_LOG = Path.home() / ".game-companion" / "vision_debug.log"


class VisionEngine:

    SYSTEM_PROMPT = """用一句话描述游戏画面，25字以内中文。

只描述你看到的关键信息：玩家在做什么、周围有什么、UI状态。
不要给建议，不要分析，只客观描述。
如果是桌面/浏览器/终端等非游戏画面，回复"非游戏画面"。

示例：
- "第一人称视角，手持铁镐，面前有煤矿和铁矿，右侧有岩浆"
- "卡牌界面，手牌有红桃同花，盲注300，剩余出牌3次"
- "非游戏画面"
"""

    def __init__(self, vision_fn=None):
        self._vision_fn = vision_fn
        self._call_count = 0

    def set_vision_fn(self, fn):
        self._vision_fn = fn

    def _log(self, msg: str):
        try:
            DEBUG_LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(DEBUG_LOG, "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
        except Exception:
            pass

    async def analyze(self, image_data: bytes) -> Dict[str, Any]:
        if not self._vision_fn:
            return {"is_game": True, "description": "游戏中", "confidence": 0.5}

        self._call_count += 1
        cid = self._call_count

        try:
            result = await self._vision_fn(image_data, self.SYSTEM_PROMPT)
            text = (result or "").strip()

            self._log(f"#{cid} VISION: {text[:100]}")

            # 判断是否为游戏画面
            is_game = "非游戏画面" not in text and "非游戏" not in text

            return {
                "is_game": is_game,
                "description": text if is_game else "",
                "confidence": 0.8 if is_game else 0,
            }

        except Exception as e:
            self._log(f"#{cid} ERROR: {e}")
            return {"is_game": True, "description": "游戏中", "confidence": 0.5}
