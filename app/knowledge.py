"""
游戏知识库加载器 — 根据检测到的游戏名注入攻略
"""

import os
from pathlib import Path

# 知识库目录
KNOWLEDGE_DIR = Path(__file__).parent.parent / "game_knowledge"

# 单例缓存
_cache = {}


def load_knowledge(game_name: str) -> str:
    """加载游戏攻略知识"""
    if game_name in _cache:
        return _cache[game_name]

    # 尝试多种匹配
    paths = [
        KNOWLEDGE_DIR / f"{game_name.lower().replace(' ', '_')}.md",
        KNOWLEDGE_DIR / f"{game_name}.md",
    ]
    # 也尝试英文名
    name_map = {
        "Minecraft": "minecraft",
        "Balatro": "balatro",
        "小丑牌": "balatro",
        "我的世界": "minecraft",
    }
    mapped = name_map.get(game_name, "")
    if mapped:
        paths.insert(0, KNOWLEDGE_DIR / f"{mapped}.md")

    for path in paths:
        if path.exists():
            content = path.read_text(encoding="utf-8")
            _cache[game_name] = content
            return content

    # 没有匹配的知识库
    return ""


def get_knowledge_for_prompt(game_name: str) -> str:
    """获取格式化的攻略知识，用于注入 AI 系统提示"""
    knowledge = load_knowledge(game_name)
    if not knowledge:
        return ""
    return f"\n\n【{game_name} 游戏攻略知识】\n{knowledge}"
