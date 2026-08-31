"""
PTT 语音输入 — 切换模式 + 自动检测
按 ~ 开始说话，再按 ~ 或停顿 3 秒自动发送
"""

import asyncio
import os
import tempfile
import subprocess
import threading
import io
import wave
from typing import Optional, Callable


class VoiceInput:

    def __init__(self):
        self._callback: Optional[Callable] = None
        self._stt_config: dict = {}
        self._mic = None
        self._recording = False
        self._stop_flag = threading.Event()
        self._main_loop = None

    def start(self, callback: Callable, config: dict = None, main_loop=None):
        self._callback = callback
        self._main_loop = main_loop
        if config:
            self._stt_config = config.get("stt", {})
        t = threading.Thread(target=self._listen, daemon=True)
        t.start()
        print("[PTT] Press ~ to start/stop. Auto-sends after 3s silence.")

    def _listen(self):
        try:
            from pynput import keyboard
            import speech_recognition as sr
        except ImportError:
            print("[PTT] Missing deps")
            return

        try:
            self._mic = sr.Microphone()
            with self._mic as source:
                sr.Recognizer().adjust_for_ambient_noise(source, duration=0.5)
            print("[PTT] Mic OK")
        except Exception as e:
            print(f"[PTT] Mic error: {e}")
            return

        TILDE = keyboard.KeyCode.from_char('`')

        def on_press(key):
            if key == TILDE:
                if not self._recording:
                    self._recording = True
                    self._stop_flag.clear()
                    threading.Thread(target=self._record_loop, daemon=True).start()
                    print("[PTT] ● Recording...")
                else:
                    self._stop_flag.set()
                    print("[PTT] ○ Stopping...")

        with keyboard.Listener(on_press=on_press, on_release=lambda k: None) as listener:
            listener.join()

    def _record_loop(self):
        """录音循环：持续录制，直到手动停止或检测到 3 秒静音"""
        import audioop
        chunks = []
        silent_frames = 0
        sample_rate = self._mic.SAMPLE_RATE
        chunk_size = 1024

        try:
            with self._mic as source:
                # 跳过开头的静音
                stream = source.stream
                while not self._stop_flag.is_set():
                    data = stream.read(chunk_size)
                    if not data:
                        break
                    rms = audioop.rms(data, 2)
                    if rms > 500:
                        break  # 检测到声音，开始真正录音

                # 录音
                while not self._stop_flag.is_set():
                    data = stream.read(chunk_size)
                    if not data:
                        break
                    chunks.append(data)
                    rms = audioop.rms(data, 2)
                    if rms < 300:  # 静音
                        silent_frames += 1
                    else:
                        silent_frames = 0

                    # 3 秒静音 → 自动停止
                    if silent_frames > sample_rate / chunk_size * 3:
                        print("[PTT] Auto-stop (silence detected)")
                        break

        except Exception as e:
            print(f"[PTT] Record error: {e}")

        self._recording = False

        if not chunks:
            print("[PTT] No audio recorded")
            return

        # 拼接音频
        raw_data = b"".join(chunks)
        duration = len(raw_data) / (sample_rate * 2)
        print(f"[PTT] Recorded {duration:.1f}s @ {sample_rate}Hz")

        if duration < 0.5:
            print("[PTT] Too short, ignored")
            return

        # 保存为 WAV
        wav_path = os.path.join(tempfile.gettempdir(), "gc_ptt.wav")
        try:
            import speech_recognition as sr
            audio = sr.AudioData(raw_data, sample_rate, 2)
            with open(wav_path, "wb") as f:
                f.write(audio.get_wav_data())
        except Exception as e:
            print(f"[PTT] WAV error: {e}")
            return

        # 转 16kHz + 识别
        text = self._transcribe(wav_path)
        if text:
            print(f'[PTT] -> "{text}"')
            if self._callback:
                loop = self._main_loop or asyncio.get_event_loop()
                asyncio.run_coroutine_threadsafe(self._callback(text), loop)
        else:
            print("[PTT] No speech detected")

    def _transcribe(self, wav_path: str) -> Optional[str]:
        """音频 → DashScope SDK"""
        try:
            # 转 16kHz
            wav_16k = wav_path + "_16k.wav"
            r = subprocess.run(
                ["ffmpeg", "-y", "-i", wav_path, "-ar", "16000", "-ac", "1", wav_16k],
                capture_output=True, timeout=10,
            )
            if r.returncode == 0:
                final_path = wav_16k
            else:
                final_path = wav_path

            cfg = self._stt_config.get("dashscope", {})
            api_key = cfg.get("api_key", "")
            if not api_key:
                return None

            os.environ["DASHSCOPE_HTTP_PROXY"] = "http://127.0.0.1:7890"
            os.environ["DASHSCOPE_HTTPS_PROXY"] = "http://127.0.0.1:7890"

            import dashscope
            from dashscope.audio.asr import Recognition
            from http import HTTPStatus

            dashscope.api_key = api_key
            recognition = Recognition(
                model="paraformer-realtime-v2",
                format="wav",
                sample_rate=16000,
                callback=None,
            )
            result = recognition.call(final_path)

            if result.status_code == HTTPStatus.OK:
                text = result.get_sentence()
                if text:
                    if isinstance(text, list):
                        if text and isinstance(text[0], dict):
                            text = "".join(t.get("text", "") for t in text)
                        else:
                            text = "".join(str(t) for t in text)
                    return text.strip() or None
            else:
                print(f"[PTT] SDK: {result.status_code} {result.message}")
            return None

        except Exception as e:
            print(f"[PTT] Error: {e}")
            return None
        finally:
            for p in [wav_path, wav_16k]:
                try:
                    os.unlink(p)
                except OSError:
                    pass
