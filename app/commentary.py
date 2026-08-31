"""
评论引擎 v2 — 简化版 + 日志
"""

import time
import hashlib
import logging
from pathlib import Path
from typing import Optional, Dict, Any
from dataclasses import dataclass, field
from collections import deque

logger = logging.getLogger(__name__)
DEBUG_LOG = Path.home() / ".game-companion" / "commentary_debug.log"


@dataclass
class GameEvent:
    type: str
    message: str
    priority: int = 0
    timestamp: float = field(default_factory=time.time)


class CommentaryEngine:

    # 冷却（秒）
    COOLDOWNS = {
        "danger": 30, "resource": 45, "progress": 60,
        "status": 45, "opportunity": 30, "death": 15, "general": 45,
    }
    MIN_INTERVAL = 10  # 两句话最小间隔

    def __init__(self, mode: str = "coach"):
        self.mode = mode
        self._last_event: Dict[str, float] = {}
        self._last_speech: float = 0
        self._message_hashes: set = set()
        self._speech_count = 0
        self._frequency = {"coach": 2.0, "caster": 1.0, "comedy": 0.8}
        self._force_interval = 60  # 强制的发言间隔（秒）

    def _log(self, msg: str):
        try:
            DEBUG_LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(DEBUG_LOG, "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
        except Exception:
            pass

    def decide(self, analysis: Dict[str, Any]) -> Optional[GameEvent]:
        if not analysis.get("is_game"):
            self._log(f"SKIP: not a game")
            return None

        event_type = analysis.get("event_type", "general")
        description = analysis.get("description", "").strip()
        confidence = analysis.get("confidence", 0)

        self._log(f"DECIDE: type={event_type} desc='{description[:40]}' conf={confidence}")

        if not description:
            self._log(f"SKIP: empty description")
            return None

        # 全局间隔
        elapsed = time.time() - self._last_speech
        min_gap = self.MIN_INTERVAL * self._frequency[self.mode]
        if self._last_speech > 0 and elapsed < min_gap:
            self._log(f"SKIP: too soon ({elapsed:.1f}s < {min_gap:.1f}s)")
            return None

        # 同类冷却
        cooldown = self.COOLDOWNS.get(event_type, 30) * self._frequency[self.mode]
        if event_type in self._last_event:
            since_last = time.time() - self._last_event[event_type]
            if since_last < cooldown:
                self._log(f"SKIP: {event_type} cooldown ({since_last:.1f}s < {cooldown:.1f}s)")
                return None

        # 去重（只检查最近5条）
        msg_hash = hashlib.md5(description.encode()).hexdigest()
        if msg_hash in self._message_hashes:
            self._log(f"SKIP: duplicate message")
            return None

        # 通过！
        priority = {"danger": 2, "death": 2, "opportunity": 1, "resource": 1,
                     "progress": 1, "status": 0, "general": 0}.get(event_type, 0)

        self._last_event[event_type] = time.time()
        self._last_speech = time.time()
        self._message_hashes.add(msg_hash)
        self._speech_count += 1

        # 保持哈希集合不过大
        if len(self._message_hashes) > 20:
            self._message_hashes = set(list(self._message_hashes)[-10:])

        self._log(f"SPEAK #{self._speech_count}: [{event_type}] {description}")

        return GameEvent(type=event_type, message=description, priority=priority)

    def set_mode(self, mode: str):
        if mode in self._frequency:
            self.mode = mode
            self._log(f"MODE: {mode}")

    def reset(self):
        self._last_event.clear()
        self._last_speech = 0
        self._message_hashes.clear()
        self._speech_count = 0
