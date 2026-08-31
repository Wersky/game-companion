"""
游戏检测引擎 — 通过 Windows 进程/窗口检测，零延迟，零 API 消耗
"""

import subprocess
import os
from typing import Optional, Dict, List


# 已知游戏特征：进程名 → 游戏名
KNOWN_GAMES: Dict[str, str] = {
    # Minecraft
    "javaw.exe": "Minecraft",
    "java.exe": "Minecraft",
    "minecraft.exe": "Minecraft",
    "Minecraft.Windows.exe": "Minecraft",
    # Balatro
    "Balatro.exe": "Balatro",
    # Steam 游戏 (通过窗口标题判断)
    "eldenring.exe": "Elden Ring",
    "cs2.exe": "CS2",
    "dota2.exe": "Dota 2",
    "valheim.exe": "Valheim",
    "terraria.exe": "Terraria",
    "stardew valley.exe": "Stardew Valley",
    "hollow_knight.exe": "Hollow Knight",
    "deadcells.exe": "Dead Cells",
    "slaythespire.exe": "Slay the Spire",
    "riskofrain2.exe": "Risk of Rain 2",
    "btd6.exe": "Bloons TD 6",
    "geometrydash.exe": "Geometry Dash",
    "celeste.exe": "Celeste",
    "hades.exe": "Hades",
    "hades2.exe": "Hades II",
    " vampire_survivors.exe": "Vampire Survivors",
    "factorio.exe": "Factorio",
    "rimworld.exe": "RimWorld",
    "projectzomboid.exe": "Project Zomboid",
    "dontstarve_steam.exe": "Don't Starve",
    "subnautica.exe": "Subnautica",
    "rocketleague.exe": "Rocket League",
    "genshinimpact.exe": "Genshin Impact",
    "starrail.exe": "Honkai: Star Rail",
    "wuthering waves.exe": "Wuthering Waves",
    "zzz.exe": "Zenless Zone Zero",
    "league of legends.exe": "League of Legends",
    "valorant.exe": "Valorant",
    "overwatch.exe": "Overwatch",
    "apex.exe": "Apex Legends",
    "pubg.exe": "PUBG",
    "fortnite.exe": "Fortnite",
    "warzone.exe": "Call of Duty: Warzone",
    "rainbow6.exe": "Rainbow Six Siege",
    "gta5.exe": "GTA V",
    "rdr2.exe": "Red Dead Redemption 2",
    "cyberpunk2077.exe": "Cyberpunk 2077",
    "baldursgate3.exe": "Baldur's Gate 3",
    "palworld.exe": "Palworld",
    "lethalcompany.exe": "Lethal Company",
    "contentwarning.exe": "Content Warning",
    "phasmophobia.exe": "Phasmophobia",
    "amongus.exe": "Among Us",
    "fallguys.exe": "Fall Guys",
    "rocketleague.exe": "Rocket League",
    # 模拟器
    "retroarch.exe": "RetroArch",
    "dolphin.exe": "Dolphin Emulator",
    "pcsx2.exe": "PCSX2",
    "rpcs3.exe": "RPCS3",
    "yuzu.exe": "Yuzu",
    "ryujinx.exe": "Ryujinx",
    "cemu.exe": "Cemu",
    "citra.exe": "Citra",
    # Epic
    "FortniteClient-Win64-Shipping.exe": "Fortnite",
    # EA
    "fifa23.exe": "FIFA 23",
    "fc24.exe": "EA FC 24",
    "apex_legends.exe": "Apex Legends",
    # Battle.net
    "Wow.exe": "World of Warcraft",
    "WowClassic.exe": "WoW Classic",
    "Diablo IV.exe": "Diablo IV",
    "Overwatch.exe": "Overwatch 2",
}


class GameDetector:
    """通过 Windows 进程/窗口检测当前游戏"""

    def __init__(self):
        self._last_game: Optional[str] = None
        self._last_pid: Optional[int] = None
        self._fg_script = None  # 缓存 PowerShell 脚本

    def detect(self) -> Optional[Dict[str, any]]:
        """
        检测当前是否在玩游戏
        返回 {"game_name": str, "process": str, "pid": int} 或 None
        """
        if os.name != "nt":
            # 非 Windows 回退
            return None

        # 1. 进程名检测
        result = self._detect_by_process()
        if result:
            return result

        # 2. 活跃窗口标题检测
        result = self._detect_by_window()
        if result:
            return result

        return None

    def _detect_by_process(self) -> Optional[Dict]:
        """扫描运行中的进程"""
        try:
            output = subprocess.check_output(
                ["powershell.exe", "-Command",
                 "Get-Process | Select-Object -ExpandProperty ProcessName"],
                timeout=5, stderr=subprocess.DEVNULL,
            ).decode("utf-8", errors="ignore")

            running = set(output.lower().split())

            for exe_name, game_name in KNOWN_GAMES.items():
                exe_lower = exe_name.lower().replace(".exe", "")
                if exe_lower in running:
                    return {
                        "game_name": game_name,
                        "process": exe_name,
                        "method": "process",
                    }

        except Exception:
            pass

        return None

    def _detect_by_window(self) -> Optional[Dict]:
        """检测前台窗口标题"""
        # 备选方法：检查活跃窗口的标题是否包含已知游戏名
        try:
            ps_script = """
Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public class WinAPI {
    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")]
    public static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);
    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
}
"@
$hwnd = [WinAPI]::GetForegroundWindow()
$sb = New-Object System.Text.StringBuilder(256)
[WinAPI]::GetWindowText($hwnd, $sb, 256)
$pid = 0
[WinAPI]::GetWindowThreadProcessId($hwnd, [ref]$pid)
Write-Host "$($sb.ToString())|$pid"
"""
            output = subprocess.check_output(
                ["powershell.exe", "-Command", ps_script],
                timeout=5, stderr=subprocess.DEVNULL,
            ).decode("utf-8", errors="ignore").strip()

            if "|" in output:
                title, pid = output.rsplit("|", 1)
                title = title.strip()

                # 窗口标题匹配已知游戏
                for game_name in set(KNOWN_GAMES.values()):
                    if game_name.lower() in title.lower():
                        return {
                            "game_name": game_name,
                            "window_title": title,
                            "method": "window",
                        }

        except Exception:
            pass

        return None

    def _get_foreground_window_title(self) -> Optional[str]:
        """获取前台窗口标题"""
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
            return buf.value
        except Exception:
            return None

    def is_game_focused(self) -> Optional[str]:
        """检测前窗是否属于游戏（ctypes 直调，无 subprocess）"""
        if os.name != "nt":
            return None

        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi

            # 1. 获取前窗进程 ID
            hwnd = user32.GetForegroundWindow()
            proc_id = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))

            # 2. 打开进程获取可执行文件名
            PROCESS_QUERY_LIMITED_INFO = 0x1000
            hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFO, False, proc_id)
            if not hproc:
                return None

            try:
                buf = ctypes.create_unicode_buffer(260)
                size = wintypes.DWORD(260)
                if psapi.GetModuleBaseNameW(hproc, None, buf, size):
                    exe_name = buf.value.lower()
                    # 写日志
                    try:
                        from pathlib import Path
                        log = Path.home() / ".game-companion" / "focus_debug.log"
                        log.parent.mkdir(parents=True, exist_ok=True)
                        import time
                        with open(log, "a", encoding="utf-8") as f:
                            matched = KNOWN_GAMES.get(exe_name, "NONE")
                            f.write(f"[{time.strftime('%H:%M:%S')}] FG={exe_name} matched={matched}\n")
                    except Exception:
                        pass
                    if exe_name in KNOWN_GAMES:
                        return KNOWN_GAMES[exe_name]
                    for k, v in KNOWN_GAMES.items():
                        if k.lower() == exe_name:
                            return v

                # 3. 进程名没匹配，检查窗口标题
                title_len = user32.GetWindowTextLengthW(hwnd)
                if title_len > 0:
                    title_buf = ctypes.create_unicode_buffer(title_len + 1)
                    user32.GetWindowTextW(hwnd, title_buf, title_len + 1)
                    title = title_buf.value
                    for game_name in set(KNOWN_GAMES.values()):
                        if game_name.lower() in title.lower():
                            return game_name

            finally:
                kernel32.CloseHandle(hproc)

        except Exception as e:
            try:
                from pathlib import Path
                log = Path.home() / ".game-companion" / "focus_debug.log"
                with open(log, "a", encoding="utf-8") as f:
                    f.write(f"[{time.strftime('%H:%M:%S')}] ERROR: {e}\n")
            except Exception:
                pass

        return None

    @property
    def current_game(self) -> Optional[str]:
        """当前检测到的游戏名"""
        result = self.detect()
        if result:
            self._last_game = result["game_name"]
            return result["game_name"]
        return None


# 快速测试
if __name__ == "__main__":
    detector = GameDetector()
    game = detector.detect()
    if game:
        print(f"检测到游戏: {game['game_name']} (方法: {game.get('method')})")
    else:
        print("未检测到游戏")
