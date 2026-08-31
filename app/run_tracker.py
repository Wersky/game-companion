"""
经验学习系统 — 基于历史对局的统计决策支持
类似简化版强化学习：记录状态→动作→结果，统计胜率指导决策
"""

import json
import time
import hashlib
from pathlib import Path
from datetime import datetime
from collections import Counter, defaultdict

RUNS_DIR = Path.home() / ".game-companion" / "runs"


class ExperienceDB:
    """对局经验数据库"""

    def __init__(self, game_name: str):
        self.game_name = game_name
        RUNS_DIR.mkdir(parents=True, exist_ok=True)

    def save_run(self, run_data: dict):
        """保存一局完整记录"""
        name = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = RUNS_DIR / f"{self.game_name}_{name}_{run_data.get('outcome','?')}.json"
        path.write_text(json.dumps(run_data, ensure_ascii=False, indent=2), encoding="utf-8")

    def get_stats(self) -> dict:
        """统计历史对局"""
        files = list(RUNS_DIR.glob(f"{self.game_name}_*.json"))
        wins = 0
        losses = 0
        total_runs = len(files)
        action_counts = Counter()
        win_actions = Counter()

        for f in files:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                outcome = data.get("outcome", "?")
                if outcome == "win":
                    wins += 1
                elif outcome == "loss":
                    losses += 1
                for d in data.get("decisions", []):
                    action = d.get("action", "")
                    action_counts[action] += 1
                    if outcome == "win":
                        win_actions[action] += 1
            except Exception:
                pass

        return {
            "total": total_runs,
            "wins": wins,
            "losses": losses,
            "winrate": wins / max(total_runs, 1),
            "top_actions": action_counts.most_common(10),
            "win_correlated": {
                k: win_actions.get(k, 0) / max(action_counts.get(k, 1), 1)
                for k, _ in action_counts.most_common(15)
            },
        }

    def get_similar_situations(self, scene: str, limit: int = 3) -> list:
        """查找与当前场景相似的历史决策"""
        files = sorted(RUNS_DIR.glob(f"{self.game_name}_*.json"), reverse=True)[:20]
        matches = []
        for f in files:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                outcome = data.get("outcome", "?")
                for d in data.get("decisions", []):
                    if scene in d.get("scene", ""):
                        matches.append({
                            "action": d.get("action"),
                            "outcome": outcome,
                            "scene": d.get("scene"),
                        })
            except Exception:
                pass
        return matches[:limit]

    def get_advice(self, scene: str, elements: list) -> str:
        """根据历史经验给出决策建议"""
        stats = self.get_stats()
        if stats["total"] < 3:
            return ""  # 经验不足

        similar = self.get_similar_situations(scene)
        advice_parts = []

        if stats["winrate"] > 0:
            advice_parts.append(f"总胜率{stats['winrate']:.0%}（{stats['wins']}胜{stats['losses']}负）")

        # 胜率关联分析
        good_actions = [k for k, v in stats["win_correlated"].items() if v > 0.6]
        if good_actions:
            advice_parts.append(f"高胜率操作：{', '.join(good_actions[:5])}")

        # 相似场景经验
        if similar:
            win_actions = [s["action"] for s in similar if s["outcome"] == "win"]
            if win_actions:
                advice_parts.append(f"此场景之前选{win_actions[0]}赢了")

        return " | ".join(advice_parts)


class RunTracker:
    """追踪一局游戏"""

    def __init__(self, game_name: str):
        self.game_name = game_name
        self.started_at = time.time()
        self.decisions = []
        self.db = ExperienceDB(game_name)

    def record(self, action: str, scene: str, state: dict = None):
        self.decisions.append({
            "step": len(self.decisions) + 1,
            "action": action,
            "scene": scene,
            "state": state or {},
        })

    def end(self, outcome: str, score: int = 0):
        run_data = {
            "game": self.game_name,
            "started": self.started_at,
            "outcome": outcome,
            "score": score,
            "decisions": self.decisions,
        }
        self.db.save_run(run_data)

        # 生成经验总结
        stats = self.db.get_stats()
        summary = f"第{stats['total']}局: {outcome} | 总{stats['wins']}胜{stats['losses']}负 | 胜率{stats['winrate']:.0%}"
        return summary
