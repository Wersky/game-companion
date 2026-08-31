"""
截屏引擎 — 支持 Windows 原生 (mss) 和 WSL 桥接 (PowerShell) 两种后端
"""

import io
import os
import subprocess
import time
from pathlib import Path
from typing import Optional, Tuple

# 尝试导入 mss（Windows 原生）
try:
    import mss
    import mss.tools
    HAS_MSS = True
except ImportError:
    HAS_MSS = False

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


class CaptureEngine:
    """屏幕截图引擎，自动选择最佳后端"""

    def __init__(self, output_dir: str = None):
        self.output_dir = output_dir or os.path.join(os.path.dirname(__file__), "..", "captures")
        os.makedirs(self.output_dir, exist_ok=True)
        self._last_capture_time = 0
        self._last_image_hash = None

    def capture(self, resize_width: int = 1024) -> Tuple[bytes, int, int]:
        """
        截取全屏，返回 (PNG bytes, width, height)
        resize_width: 宽度压缩目标（减少 vision API tokens），0 表示不压缩
        """
        raw = self._capture_raw()

        if not HAS_PIL or resize_width <= 0:
            return raw

        # 压缩
        img = Image.open(io.BytesIO(raw))
        w, h = img.size
        if resize_width and w > resize_width:
            ratio = resize_width / w
            new_h = int(h * ratio)
            img = img.resize((resize_width, new_h), Image.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        self._last_capture_time = time.time()
        return buf.getvalue(), img.width, img.height

    def _capture_raw(self) -> bytes:
        """原始截屏，自动选择后端"""
        if HAS_MSS:
            return self._capture_mss()
        else:
            return self._capture_powershell()

    def _capture_mss(self) -> bytes:
        """Windows 原生截屏 — mss 库"""
        with mss.mss() as sct:
            monitor = sct.monitors[1]  # 主显示器
            screenshot = sct.grab(monitor)
            return mss.tools.to_png(screenshot.rgb, screenshot.size)

    def _capture_powershell(self) -> bytes:
        """WSL 桥接截屏 — PowerShell（开发/回退用）"""
        tmp_path = "/tmp/game_companion_capture.png"
        ps_script = f"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$screen = [System.Windows.Forms.Screen]::PrimaryScreen
$bmp = New-Object System.Drawing.Bitmap $screen.Bounds.Width, $screen.Bounds.Height
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($screen.Bounds.X, $screen.Bounds.Y, 0, 0, $screen.Bounds.Size)
$bmp.Save('{tmp_path}', [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose()
$bmp.Dispose()
"""
        subprocess.run(
            ["powershell.exe", "-Command", ps_script],
            capture_output=True, timeout=10, check=True
        )
        with open(tmp_path, "rb") as f:
            return f.read()

    def save_screenshot(self, data: bytes, name: str = None) -> str:
        """保存截图到磁盘，返回路径"""
        if name is None:
            name = f"capture_{int(time.time())}.png"
        path = os.path.join(self.output_dir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    @property
    def backend_name(self) -> str:
        if HAS_MSS:
            return "mss (native)"
        return "powershell (WSL bridge)"
