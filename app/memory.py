"""
游戏记忆系统 — 持久化存储 AI 学到的操作和规则
"""

import json
import os
from pathlib import Path
from typing import Optional

MEMORY_DIR = Path.home() / ".game-companion" / "memory"


def _ensure_dir():
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)


def save_memory(game_name: str, data: dict):
    """保存游戏记忆到磁盘"""
    _ensure_dir()
    path = MEMORY_DIR / f"{game_name.lower().replace(' ', '_')}.json"
    existing = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, IOError):
            pass
    existing.update(data)
    path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")


def load_memory(game_name: str) -> dict:
    """加载游戏记忆"""
    _ensure_dir()
    path = MEMORY_DIR / f"{game_name.lower().replace(' ', '_')}.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, IOError):
            pass
    return {}


class GameMemory:
    """AI 的游戏学习记忆"""

    def __init__(self, game_name: str):
        self.game_name = game_name
        self.data = load_memory(game_name)

    def remember_button(self, label: str, x: float, y: float, context: str = ""):
        """记住按钮位置"""
        key = f"btn:{label}"
        self.data[key] = {"x": x, "y": y, "context": context}
        self._save()

    def remember_sequence(self, name: str, steps: list):
        """记住操作流程：例如 ['开始游戏','选择牌组','确认']"""
        key = f"seq:{name}"
        self.data[key] = steps
        self._save()

    def remember_rule(self, rule: str):
        """记住游戏规则"""
        rules = self.data.get("rules", [])
        if rule not in rules:
            rules.append(rule)
            self.data["rules"] = rules
            self._save()

    def remember_state(self, state_name: str):
        """记录到达过的状态：'主菜单','选牌界面','商店','游戏中'"""
        states = self.data.get("states", [])
        if state_name not in states:
            states.append(state_name)
            self.data["states"] = states
            self._save()

    def get_button(self, label: str) -> Optional[dict]:
        """查找已知按钮"""
        return self.data.get(f"btn:{label}")

    def get_sequence(self, name: str) -> Optional[list]:
        """获取已知流程"""
        return self.data.get(f"seq:{name}")

    def get_rules(self) -> list:
        return self.data.get("rules", [])

    def get_states(self) -> list:
        return self.data.get("states", [])

    def get_memory_prompt(self) -> str:
        """生成记忆提示文本，注入到 AI prompt 中"""
        parts = []
        buttons = {k: v for k, v in self.data.items() if k.startswith("btn:")}
        if buttons:
            parts.append("已知按钮：")
            for k, v in buttons.items():
                parts.append(f"  {k[4:]} → ({v['x']:.2f}, {v['y']:.2f})")

        sequences = {k: v for k, v in self.data.items() if k.startswith("seq:")}
        if sequences:
            parts.append("已知操作流程：")
            for k, v in sequences.items():
                parts.append(f"  {k[4:]}: {' → '.join(v)}")

        rules = self.data.get("rules", [])
        if rules:
            parts.append("已学规则：")
            for r in rules:
                parts.append(f"  - {r}")

        return "\n".join(parts) if parts else ""

    def _save(self):
        save_memory(self.game_name, self.data)
