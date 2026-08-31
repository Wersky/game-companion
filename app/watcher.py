"""
游戏观战主调度器 — 协调截屏、分析、评论、语音四大模块
"""

import asyncio
import time
import logging
from typing import Optional, Callable

from .capture import CaptureEngine
from .vision import VisionEngine
from .commentary import CommentaryEngine, GameEvent
from .tts import TTSEngine
from .game_detect import GameDetector

logger = logging.getLogger(__name__)


class GameWatcher:
    """游戏观战主调度器"""

    def __init__(self, vision_fn=None, brain_fn=None):
        self.capture = CaptureEngine()
        self.vision = VisionEngine(vision_fn)
        self.commentary = CommentaryEngine(mode="coach")
        self.tts = TTSEngine()
        self.detector = GameDetector()
        self._brain_fn = brain_fn

        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._interval = 2.0  # 截屏间隔（秒）
        self._on_commentary: Optional[Callable] = None  # 评论回调
        self._on_status: Optional[Callable] = None       # 状态回调
        self._stats = {
            "captures": 0,
            "analyses": 0,
            "speeches": 0,
            "silences": 0,
            "started_at": None,
        }

    async def start(self, interval: float = 2.0, mode: str = "coach"):
        """开始观战"""
        if self._running:
            return

        self._interval = max(1.0, min(10.0, interval))
        self.commentary.set_mode(mode)
        self._running = True
        self._stats["started_at"] = time.time()

        await self.tts.start()
        self._task = asyncio.create_task(self._watch_loop())
        logger.info(f"Watcher started: interval={self._interval}s, mode={mode}")

    async def stop(self):
        """停止观战"""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self.tts.stop()
        logger.info("Watcher stopped")

    async def ask(self, question: str) -> str:
        """PTT 提问：截屏 → 知识库 → DeepSeek 联网回答"""
        try:
            img_data, w, h = self.capture.capture(resize_width=1024)
            desc = await self.vision._vision_fn(img_data, self.vision.SYSTEM_PROMPT)
            desc = desc.strip()

            detected = self.detector.detect()
            game_name = detected["game_name"] if detected else "游戏"

            # 加载知识库
            from app.knowledge import load_knowledge
            knowledge = load_knowledge(game_name)

            if self._brain_fn:
                context = f"画面：{desc}"
                if knowledge:
                    context += f"\n\n【{game_name}攻略知识】\n{knowledge[:2000]}"
                context += f"\n\n玩家问：{question}\n\n结合以上信息回答（30字内中文）。如有不确定信息请联网搜索。"

                answer = await self._brain_fn(context, game_name)
                return answer.strip()
            return desc[:30]

        except Exception as e:
            return f"分析失败：{e}"

    async def _watch_loop(self):
        """主循环：检测 → 截屏 → 分析 → 决定 → 播报"""
        while self._running:
            try:
                loop_start = time.time()

                # 第1步：进程检测（无截图，无 API 消耗）
                detected = self.detector.detect()
                game_name = detected["game_name"] if detected else None

                # 没检测到任何游戏进程 → 跳过
                if not game_name:
                    if self._on_status:
                        self._on_status({
                            "game_name": None, "focused": False,
                            "captures": self._stats["captures"],
                            "analyses": self._stats["analyses"],
                            "speeches": self._stats["speeches"],
                            "fps": 0,
                        })
                    await asyncio.sleep(self._interval)
                    continue

                # 第2步：前窗检测（游戏在跑，但用户在玩吗？）
                focused_game = self.detector.is_game_focused()

                if self._on_status:
                    self._on_status({
                        "game_name": game_name, "focused": bool(focused_game),
                        "captures": self._stats["captures"],
                        "analyses": self._stats["analyses"],
                        "speeches": self._stats["speeches"],
                        "fps": 0,
                    })

                # 切出去了 → 不截屏，省资源
                if not focused_game:
                    await asyncio.sleep(self._interval)
                    continue

                # ── 以下是真正在玩游戏的逻辑 ──

                # 3. 截屏
                img_data, w, h = self.capture.capture(resize_width=1024)
                self._stats["captures"] += 1

                # 更新状态
                if self._on_status:
                    self._on_status({
                        "captures": self._stats["captures"],
                        "analyses": self._stats["analyses"],
                        "speeches": self._stats["speeches"],
                        "fps": round(1.0 / max(0.1, time.time() - loop_start), 1),
                        "game_name": game_name,
                        "focused": True,
                    })

                # 4. 视觉描述（眼）
                analysis = await self.vision.analyze(img_data)
                self._stats["analyses"] += 1

                if not analysis.get("is_game"):
                    self._stats["silences"] += 1
                    await asyncio.sleep(self._interval)
                    continue

                # 5. 策略分析（脑）— DeepSeek 深度思考
                brain_advice = analysis["description"]  # 默认用视觉描述
                if self._brain_fn and analysis["description"]:
                    try:
                        brain_advice = await self._brain_fn(
                            analysis["description"], game_name
                        )
                        brain_advice = brain_advice.strip()
                        logger.info(f"Brain: {brain_advice[:60]}")
                    except Exception as e:
                        logger.warning(f"Brain error: {e}")

                # 6. 评论决策（用大脑的输出）
                analysis_for_decide = {
                    "is_game": True,
                    "event_type": "general",
                    "description": brain_advice,
                    "confidence": 0.8,
                }
                event = self.commentary.decide(analysis_for_decide)

                # 暴力兜底：超过强制间隔没说话 → 强制说
                if not event and time.time() - self.commentary._last_speech > self.commentary._force_interval:
                    msg = brain_advice if brain_advice else f"{game_name}游戏进行中"
                    event = GameEvent(type="general", message=msg[:25], priority=0)

                if event:
                    logger.info(f"Speaking: [{event.type}] {event.message}")
                    await self.tts.speak(event.message, interrupt=(event.priority >= 2))
                    self._stats["speeches"] += 1
                    if self._on_commentary:
                        self._on_commentary({
                            "type": event.type,
                            "message": event.message,
                            "priority": event.priority,
                            "timestamp": event.timestamp,
                        })
                else:
                    self._stats["silences"] += 1

                # 6. 等待下一轮
                elapsed = time.time() - loop_start
                wait = max(0, self._interval - elapsed)
                await asyncio.sleep(wait)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Watch loop error: {e}")
                await asyncio.sleep(1.0)

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def stats(self) -> dict:
        d = dict(self._stats)
        if self._stats["started_at"]:
            d["uptime"] = round(time.time() - self._stats["started_at"])
        return d

    def on_commentary(self, callback: Callable):
        """设置评论回调"""
        self._on_commentary = callback

    def on_status(self, callback: Callable):
        """设置状态回调"""
        self._on_status = callback
