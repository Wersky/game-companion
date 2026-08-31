"""
游戏 UI 知识图谱 — AI 对游戏界面的结构化理解

核心概念:
  Scene   = 一个游戏界面（如"盲注选择界面"）
  Element = 界面上的 UI 元素（按钮/标签/选项）
  Role    = 元素的角色（button=可点击按钮, label=纯文字标签, selectable=可选中项）
  Transition = 点击某元素后去往哪个场景

知识在游戏过程中自动积累，持久化到磁盘，下次启动自动加载。
"""

import json
import time
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

KNOWLEDGE_DIR = Path("D:/hermes agent/game-companion/knowledge")


class Element:
    """UI 元素"""
    __slots__ = ("label", "role", "x", "y", "w", "h", "confidence",
                 "clicked_count", "last_effect")

    def __init__(self, label: str, role: str = "unknown",
                 x: float = 0, y: float = 0, w: float = 0.05, h: float = 0.03):
        self.label = label
        self.role = role          # "button" | "selectable" | "label" | "toggle" | "input"
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.confidence = 0.5     # 角色判断的置信度
        self.clicked_count = 0
        self.last_effect = ""     # 上次点击后的效果描述

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "role": self.role,
            "x": self.x, "y": self.y, "w": self.w, "h": self.h,
            "confidence": self.confidence,
            "clicked_count": self.clicked_count,
            "last_effect": self.last_effect,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Element":
        e = cls(d["label"], d.get("role", "unknown"),
                d.get("x", 0), d.get("y", 0),
                d.get("w", 0.05), d.get("h", 0.03))
        e.confidence = d.get("confidence", 0.5)
        e.clicked_count = d.get("clicked_count", 0)
        e.last_effect = d.get("last_effect", "")
        return e


class Scene:
    """一个游戏场景/界面"""
    __slots__ = ("scene_id", "descriptions", "elements", "transitions",
                 "visit_count", "last_visited")

    def __init__(self, scene_id: str):
        self.scene_id = scene_id
        self.descriptions = []    # Qwen 给出的各种场景描述
        self.elements: dict[str, Element] = {}  # label → Element
        self.transitions: dict[str, str] = {}   # element_label → target_scene_id
        self.visit_count = 0
        self.last_visited = 0.0

    def add_element(self, el: Element):
        key = el.label
        if key in self.elements:
            existing = self.elements[key]
            # 更新位置（平均）
            existing.x = (existing.x * existing.clicked_count + el.x) / (existing.clicked_count + 1)
            existing.y = (existing.y * existing.clicked_count + el.y) / (existing.clicked_count + 1)
            if el.role != "unknown" and existing.role == "unknown":
                existing.role = el.role
        else:
            self.elements[key] = el

    def record_transition(self, element_label: str, target_scene_id: str, effect: str = ""):
        self.transitions[element_label] = target_scene_id
        if element_label in self.elements:
            self.elements[element_label].last_effect = effect
            self.elements[element_label].clicked_count += 1

    def get_unexplored(self) -> list[Element]:
        """返回本场景中还没点击过的元素"""
        return [e for e in self.elements.values() if e.clicked_count == 0]

    def get_best_action(self) -> Optional[Element]:
        """返回最应该点击的元素（优先级：button > selectable > unknown > label）"""
        order = {"button": 3, "selectable": 2, "unknown": 1, "label": 0, "toggle": 1, "input": 2}
        candidates = [e for e in self.elements.values() if e.clicked_count < 3]
        if not candidates:
            return None
        candidates.sort(key=lambda e: (order.get(e.role, 0), e.confidence), reverse=True)
        return candidates[0]

    def to_dict(self) -> dict:
        return {
            "scene_id": self.scene_id,
            "descriptions": self.descriptions,
            "elements": {k: v.to_dict() for k, v in self.elements.items()},
            "transitions": self.transitions,
            "visit_count": self.visit_count,
            "last_visited": self.last_visited,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Scene":
        s = cls(d["scene_id"])
        s.descriptions = d.get("descriptions", [])
        s.elements = {k: Element.from_dict(v) for k, v in d.get("elements", {}).items()}
        s.transitions = d.get("transitions", {})
        s.visit_count = d.get("visit_count", 0)
        s.last_visited = d.get("last_visited", 0)
        return s


class KnowledgeGraph:
    """游戏 UI 知识图谱"""

    def __init__(self, game_name: str):
        self.game_name = game_name
        self.scenes: dict[str, Scene] = {}
        self._file = KNOWLEDGE_DIR / f"{game_name.lower()}.json"
        self._dirty = False
        KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)

    def load(self) -> bool:
        """从磁盘加载已有知识"""
        if not self._file.exists():
            return False
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            for sid, sd in data.get("scenes", {}).items():
                self.scenes[sid] = Scene.from_dict(sd)
            logger.info(f"加载知识图谱: {len(self.scenes)} 个场景")
            return True
        except Exception as e:
            logger.warning(f"知识图谱加载失败: {e}")
            return False

    def save(self):
        """保存到磁盘"""
        data = {
            "game": self.game_name,
            "version": 2,
            "updated": datetime.now().isoformat(),
            "scenes": {sid: s.to_dict() for sid, s in self.scenes.items()},
        }
        self._file.write_text(json.dumps(data, ensure_ascii=False, indent=2))
        self._dirty = False

    def find_scene(self, description: str) -> Optional[Scene]:
        """根据 Qwen 的场景描述查找匹配的场景"""
        # 精确匹配
        for s in self.scenes.values():
            if description in s.descriptions:
                s.last_visited = time.time()
                s.visit_count += 1
                return s
        # 模糊匹配：场景描述的关键词重叠
        desc_words = set(description)
        best, best_score = None, 0
        for s in self.scenes.values():
            for d in s.descriptions:
                overlap = len(desc_words & set(d)) / max(len(desc_words | set(d)), 1)
                if overlap > best_score and overlap > 0.3:
                    best_score = overlap
                    best = s
        if best:
            best.descriptions.append(description)
            best.last_visited = time.time()
            best.visit_count += 1
            return best
        return None

    def create_scene(self, description: str) -> Scene:
        """创建新场景"""
        # 用描述的前几个字生成 ID
        sid = f"scene_{len(self.scenes):03d}"
        scene = Scene(sid)
        scene.descriptions.append(description)
        self.scenes[sid] = scene
        self._dirty = True
        return scene

    def get_or_create_scene(self, description: str) -> Scene:
        """查找或创建场景"""
        scene = self.find_scene(description)
        if scene is None:
            scene = self.create_scene(description)
        return scene

    def record_observation(self, scene_desc: str, elements: list[dict]):
        """记录一帧的观察结果（Qwen 识别后调用）"""
        scene = self.get_or_create_scene(scene_desc)
        for e in elements:
            label = e.get("label", "")
            if not label:
                continue
            # 优先用 Qwen 给的 role，没有才本地推断
            role = e.get("role", "")
            if not role or role == "unknown":
                role = self._infer_role(label, scene_desc)
            el = Element(
                label=label, role=role,
                x=e.get("x", 0), y=e.get("y", 0),
                w=e.get("w", 0.05), h=e.get("h", 0.03),
            )
            scene.add_element(el)
        self._dirty = True

    def record_action(self, from_scene_desc: str, element_label: str,
                      to_scene_desc: str, effect: str = ""):
        """记录一个动作的结果（点击后调用）"""
        from_scene = self.get_or_create_scene(from_scene_desc)
        to_scene = self.get_or_create_scene(to_scene_desc)
        from_scene.record_transition(element_label, to_scene.scene_id, effect)
        self._dirty = True

    def _infer_role(self, label: str, scene_desc: str) -> str:
        """推断元素的 UI 角色"""
        # 明确的按钮文字
        button_keywords = ["开始", "退出", "设置", "返回", "确定", "取消", "确认",
                          "继续", "跳过", "下一个", "选择", "Play", "Start", "Quit",
                          "Exit", "OK", "Yes", "No", "Next", "Skip", "Select"]
        for kw in button_keywords:
            if kw.lower() in label.lower():
                return "button"

        # 纯数字/金额/分数（可能混合中文单位） → 标签
        cleaned = label.replace("$", "").replace(",", "").replace(".", "").replace(" ", "")
        # 去除常见中文后缀
        for suffix in ["分", "筹码", "金币", "元", "块", "回合", "倍", "级", "张"]:
            cleaned = cleaned.replace(suffix, "")
        if cleaned.isdigit() and len(cleaned) > 0:
            return "label"

        # 短文本 + 不含动词 → 大概率标签
        if len(label) <= 3:
            return "label"

        return "unknown"

    def get_exploration_target(self, current_scene_desc: str) -> Optional[dict]:
        """
        探索模式：返回当前场景中应该探索的下一个元素。
        优先探索未点击的 button，其次是未点击的 selectable，
        都没了才考虑已点击过的。
        """
        scene = self.find_scene(current_scene_desc)
        if scene is None:
            return None

        # 1. 未探索的 button
        for e in scene.elements.values():
            if e.clicked_count == 0 and e.role == "button":
                return e.to_dict()

        # 2. 未探索的其他元素
        for e in scene.elements.values():
            if e.clicked_count == 0:
                return e.to_dict()

        # 3. 都探索过了，重试 button
        for e in scene.elements.values():
            if e.role == "button" and e.clicked_count < 3:
                return e.to_dict()

        # 4. 全探索完了
        return None

    def get_scene_context(self, scene_desc: str) -> str:
        """
        策略模式：为 AI 决策提供当前场景的结构化上下文。
        返回一段文字描述场景内的元素及其角色。
        """
        scene = self.find_scene(scene_desc)
        if scene is None:
            return f"未知场景: {scene_desc}"

        lines = [f"场景: {scene.scene_id} (访问{scene.visit_count}次)"]
        lines.append("元素:")
        for e in scene.elements.values():
            role_tag = {"button": "[按钮]", "selectable": "[可选项]", "label": "[标签]",
                       "unknown": "[未知]", "toggle": "[开关]", "input": "[输入]"}.get(e.role, "[?]")
            trans = f" → {scene.transitions.get(e.label, '?')}" if e.label in scene.transitions else ""
            lines.append(f"  {role_tag} {e.label} (点击{e.clicked_count}次){trans}")
        return "\n".join(lines)

    def mark_as_label(self, element_label: str, scene_desc: str):
        """手动标记某元素为纯标签（非按钮）"""
        scene = self.find_scene(scene_desc)
        if scene and element_label in scene.elements:
            scene.elements[element_label].role = "label"
            scene.elements[element_label].confidence = 1.0
            self._dirty = True

    @property
    def stats(self) -> dict:
        total_elements = sum(len(s.elements) for s in self.scenes.values())
        explored = sum(
            sum(1 for e in s.elements.values() if e.clicked_count > 0)
            for s in self.scenes.values()
        )
        return {
            "scenes": len(self.scenes),
            "elements": total_elements,
            "explored": explored,
            "file": str(self._file),
        }
