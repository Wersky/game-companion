"""
TTS 语音引擎 — edge-tts 生成 + Windows 音频播放
"""

import subprocess
import tempfile
import os
import asyncio
from pathlib import Path
from typing import Optional


class TTSEngine:
    """文本转语音引擎"""

    VOICES = {
        "xiaoxiao": "zh-CN-XiaoxiaoNeural",      # 女声，活泼自然（默认）
        "yunxi": "zh-CN-YunxiNeural",             # 男声，沉稳
        "xiaoyi": "zh-CN-XiaoyiNeural",           # 女声，温柔
        "yunyang": "zh-CN-YunyangNeural",         # 男声，新闻播报
    }

    def __init__(self, voice: str = "xiaoxiao"):
        self.voice = self.VOICES.get(voice, voice)
        self._speaking = False
        self._queue = asyncio.Queue()
        self._task: Optional[asyncio.Task] = None

    async def start(self):
        """启动 TTS 消费循环"""
        if self._task is None:
            self._task = asyncio.create_task(self._consume())

    async def stop(self):
        """停止 TTS"""
        if self._task:
            self._task.cancel()
            self._task = None

    async def speak(self, text: str, interrupt: bool = False):
        """将文本加入播放队列"""
        import logging
        logger = logging.getLogger("tts")
        logger.info(f"TTS queue: {text[:50]}")
        if interrupt:
            while not self._queue.empty():
                try:
                    self._queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
        await self._queue.put(text)

    async def _consume(self):
        """后台消费队列"""
        import logging
        logger = logging.getLogger("tts")
        while True:
            try:
                text = await self._queue.get()
                logger.info(f"TTS playing: {text[:30]}")
                self._speaking = True
                await self._speak_sync(text)
                self._speaking = False
                logger.info("TTS done")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"TTS consumer error: {e}")
                import traceback
                traceback.print_exc()
                self._speaking = False

    async def _speak_sync(self, text: str):
        """同步生成并播放语音"""
        import os as _os
        env = {**_os.environ, "http_proxy": "http://127.0.0.1:7890", "https_proxy": "http://127.0.0.1:7890"}

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            mp3_path = f.name

        try:
            proc = await asyncio.create_subprocess_exec(
                "edge-tts", "--voice", self.voice, "--text", text,
                "--write-media", mp3_path,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            _, stderr = await proc.communicate()
            if proc.returncode != 0:
                import logging
                logging.getLogger("tts").error(f"edge-tts failed: {stderr.decode()[:200]}")
                return

            if _os.name == "nt":
                await self._play_windows(mp3_path)
            else:
                await self._play_linux(mp3_path)

        except Exception as e:
            import logging
            logging.getLogger("tts").error(f"TTS error: {e}")
        finally:
            try:
                _os.unlink(mp3_path)
            except OSError:
                pass

    async def _play_windows(self, path: str):
        """Windows 播放"""
        wav_path = path + ".wav"
        try:
            # ffmpeg 转 PCM
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-y", "-i", path, "-acodec", "pcm_s16le", wav_path,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
            if proc.returncode != 0:
                import logging
                logging.getLogger("tts").error(f"ffmpeg failed: {stderr.decode()[:200]}")
                return

            # PowerShell 播放（用 escaped 双引号）
            ps = f'[System.Reflection.Assembly]::LoadWithPartialName("System.Windows.Forms"); (New-Object System.Media.SoundPlayer "{wav_path}").PlaySync()'
            proc = await asyncio.create_subprocess_exec(
                "powershell.exe", "-Command", ps,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
            if proc.returncode != 0:
                import logging
                logging.getLogger("tts").error(f"Playback failed: {stderr.decode()[:200]}")
        except Exception as e:
            import logging
            logging.getLogger("tts").error(f"Play error: {e}")
        finally:
            try:
                os.unlink(wav_path)
            except OSError:
                pass

    async def _play_linux(self, path: str):
        """Linux 播放"""
        await asyncio.create_subprocess_exec(
            "ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

    def _kill_playing(self):
        """尝试中断当前播放（尽力而为）"""
        # Windows: 杀掉之前的 powershell 播放进程
        if os.name == "nt":
            try:
                subprocess.run(
                    ["powershell.exe", "-Command",
                     "Get-Process | Where-Object {$_.MainWindowTitle -eq ''} | Stop-Process -Force"],
                    capture_output=True, timeout=5
                )
            except Exception:
                pass

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()
