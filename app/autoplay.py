"""
AutoPlay 引擎 v5 — 知识驱动架构

阶段 1 (探索): 系统性地点击每个 UI 元素，构建场景地图
阶段 2 (策略): 用已知的 UI 结构指导 DeepSeek 做策略决策

核心理念: AI 不再每帧从零猜 UI，而是先建地图再导航。
"""

import asyncio
import time
import json
import re
import logging
from typing import Optional
from datetime import datetime

from app.knowledge_graph import KnowledgeGraph, Element, Scene

logger = logging.getLogger(__name__)


def ts():
    return datetime.now().strftime("%H:%M:%S")


class AutoPlayEngine:
    """知识驱动的自动托管引擎"""

    # 探索阶段：每个场景最多探索这么多次
    MAX_EXPLORE_PER_SCENE = 15
    # 探索阶段：连续这么多次无新发现就切换到策略模式
    EXPLORE_PATIENCE = 5

    def __init__(self, vision_fn, brain_fn):
        self.vision_fn = vision_fn
        self.brain_fn = brain_fn
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._screen_w = 1920
        self._screen_h = 1080
        self._step = 0
        self._actions = 0
        self._history: list[dict] = []
        self._status_cb = None

        # 模式控制
        self._mode = "explore"  # "explore" | "strategy"
        self._explore_streak = 0  # 连续无新发现计数
        self._last_scene = ""

        # 知识图谱（持久化）
        self._kg: Optional[KnowledgeGraph] = None

    def on_status(self, cb):
        self._status_cb = cb

    def _push(self, **kw):
        if self._status_cb:
            try:
                self._status_cb({**kw, "step": self._step, "time": ts()})
            except Exception:
                pass

    # ═══════════════════════════════════════════════════════════
    # 生命周期
    # ═══════════════════════════════════════════════════════════

    async def start(self, game_name: str = "Balatro"):
        if self._running:
            return
        self._game_name = game_name
        self._running = True
        self._step = 0
        self._actions = 0
        self._history = []
        self._mode = "explore"
        self._explore_streak = 0
        self._last_scene = ""

        # 加载/创建知识图谱
        self._kg = KnowledgeGraph(game_name)
        loaded = self._kg.load()
        if loaded:
            stats = self._kg.stats
            print(f"[{ts()}] 加载知识图谱: {stats['scenes']}场景 {stats['explored']}/{stats['elements']}元素已探索")
            # 有足够知识了 → 直接策略模式
            if stats['explored'] >= 10 and stats['scenes'] >= 3:
                self._mode = "strategy"
                print(f"[{ts()}] 知识充足，直接进入策略模式")
        else:
            print(f"[{ts()}] 新建知识图谱，开始探索模式")

        import pyautogui
        self._screen_w, self._screen_h = pyautogui.size()
        print(f"[{ts()}] AutoPlay v5 启动 {self._screen_w}x{self._screen_h} 模式={self._mode}")
        self._push(status="started", mode=self._mode)

        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

        if self._kg:
            self._kg.save()
            stats = self._kg.stats
            print(f"[{ts()}] 知识已保存: {stats['scenes']}场景 {stats['elements']}元素")
        print(f"[{ts()}] AutoPlay 停止 ({self._actions} 步)")
        self._push(status="stopped")

    # ═══════════════════════════════════════════════════════════
    # 主循环
    # ═══════════════════════════════════════════════════════════

    async def _loop(self):
        import pyautogui
        pyautogui.FAILSAFE = True
        from app.capture import CaptureEngine
        capture = CaptureEngine()
        last_img_hash = None
        import hashlib

        while self._running:
            self._step += 1
            s = self._step

            try:
                # 1. 截屏
                img, _, _ = capture.capture(resize_width=640)

                # 去重
                h = hashlib.md5(img[:1000]).hexdigest()
                if h == last_img_hash:
                    await asyncio.sleep(0.3)
                    continue
                last_img_hash = h

                self._push(status="capture", step=s)

                # 2. 观察：识别场景 + 元素
                elements, scene_desc = await self._observe(img)
                if not elements:
                    await asyncio.sleep(0.5)
                    continue

                # 记录到知识图谱
                self._kg.record_observation(scene_desc, elements)

                # 打印当前场景信息
                ctx = self._kg.get_scene_context(scene_desc)
                print(f"[{ts()}] 步{s} [{self._mode}] {scene_desc}")
                print(ctx)

                # 3. 决策（探索 or 策略）
                decision = await self._decide(elements, scene_desc)
                if not decision:
                    await asyncio.sleep(0.5)
                    continue

                # 4. 执行
                label = decision.get("label", "?")
                x = int(decision["x"] * self._screen_w)
                y = int(decision["y"] * self._screen_h)
                print(f"[{ts()}] 步{s}: 点 {label} ({x},{y})")

                pyautogui.moveTo(x, y, duration=0.1)
                pyautogui.click()
                self._actions += 1
                self._history.append({"label": label, "scene": scene_desc})

                # 5. 观察结果
                await asyncio.sleep(1.5)
                img2, _, _ = capture.capture(resize_width=640)
                _, new_scene = await self._observe(img2)

                # 记录转换
                effect = "画面变化" if new_scene != scene_desc else "无变化"
                self._kg.record_action(scene_desc, label, new_scene, effect)

                if new_scene != scene_desc:
                    print(f"[{ts()}] → 场景变化: {scene_desc} → {new_scene}")
                    self._last_scene = new_scene
                else:
                    print(f"[{ts()}] → 画面无变化")

                self._push(status="click", step=s, label=label, scene=scene_desc)

                # 定期保存知识
                if self._step % 10 == 0:
                    self._kg.save()

            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[{ts()}] 步{s} 异常: {e}")
                import traceback
                traceback.print_exc()
                await asyncio.sleep(1.0)

    # ═══════════════════════════════════════════════════════════
    # 观察：Qwen 识别场景 + 元素 + 尝试推断角色
    # ═══════════════════════════════════════════════════════════

    async def _observe(self, img_data: bytes) -> tuple[list[dict], str]:
        """用 Qwen 观察一帧，返回 (elements, scene_description)"""
        prompt = """分析这张游戏截图。

1. 场景描述：用一句话（15字以内）描述当前画面的功能。例如"盲注选择界面"、"主菜单"。
2. UI 元素：列出画面上所有可见的 UI 元素（按钮、标签、选项、滑块等）。

对每个元素，判断它的【角色】：
- button: 可点击的按钮（开始、退出、确定、继续、下一个等）
- selectable: 可选中但不能直接触发动作的选项（如列表项、选项卡）
- label: 纯文字标签、标题、数值显示（不可点击）
- toggle: 开关/复选框
- input: 输入框

返回JSON格式：
{
  "scene": "盲注选择界面",
  "elements": [
    {"label": "开始游戏", "role": "button", "x": 0.5, "y": 0.6, "w": 0.12, "h": 0.05},
    {"label": "小盲注", "role": "selectable", "x": 0.3, "y": 0.4, "w": 0.08, "h": 0.04},
    {"label": "300分", "role": "label", "x": 0.5, "y": 0.3, "w": 0.06, "h": 0.03}
  ]
}

x/w相对于画面宽度(0~1)，y/h相对于画面高度(0~1)。
不确定宽高时给 w=0.08, h=0.04。
只返回JSON，不要其他文字。"""

        try:
            import base64
            from main import _make_api_fn, load_config
            config = load_config()
            vcfg = config.get("vision", {})
            provider = vcfg.get("provider", "dashscope")
            pcfg = vcfg.get(provider, {})
            api = _make_api_fn(pcfg.get("api_base"), pcfg.get("api_key"), pcfg.get("model"))
            img_b64 = base64.b64encode(img_data).decode()

            result = await api([
                {"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
                    {"type": "text", "text": prompt},
                ]},
            ], max_tokens=800, temperature=0.1)

            text = result.strip()

            # 解析 JSON
            m = re.search(r'\{.*\}', text, re.DOTALL)
            if m:
                try:
                    data = json.loads(m.group(0))
                    scene = data.get("scene", "未知")
                    elements = data.get("elements", [])
                    if isinstance(elements, list):
                        labels_roles = [(e.get("label", "")[:12], e.get("role", "?"))
                                       for e in elements[:10]]
                        print(f"[{ts()}] 画面: {scene}")
                        print(f"[{ts()}] 元素: {labels_roles}")
                        return elements, scene
                except json.JSONDecodeError as e:
                    print(f"[{ts()}] JSON 解析失败: {e}")

            print(f"[{ts()}] 识图失败: {text[:100]}")
            return [], "未知"
        except Exception as e:
            print(f"[{ts()}] 识图异常: {e}")
            return [], "未知"

    # ═══════════════════════════════════════════════════════════
    # 决策：探索 or 策略
    # ═══════════════════════════════════════════════════════════

    async def _decide(self, elements: list[dict], scene_desc: str) -> Optional[dict]:
        """根据当前模式选择决策方式"""
        if self._mode == "explore":
            return await self._decide_explore(elements, scene_desc)
        else:
            return await self._decide_strategy(elements, scene_desc)

    async def _decide_explore(self, elements: list[dict], scene_desc: str) -> Optional[dict]:
        """探索模式：系统性地尝试每个元素"""

        # 1. 从知识图谱中找未探索的元素
        target = self._kg.get_exploration_target(scene_desc)
        if target:
            # 在当前帧的元素中匹配
            for e in elements:
                if e.get("label") == target["label"]:
                    print(f"[{ts()}] 探索: {e['label']} (角色={target.get('role','?')})")
                    return e

        # 2. 没有未探索的元素 → 检查是否该切换到策略模式
        scene = self._kg.find_scene(scene_desc)
        if scene:
            unexplored = scene.get_unexplored()
            if not unexplored:
                self._explore_streak += 1
                print(f"[{ts()}] 场景已探索完毕 (连续{self._explore_streak}次)")
                if self._explore_streak >= self.EXPLORE_PATIENCE:
                    self._mode = "strategy"
                    self._kg.save()
                    print(f"[{ts()}] ★ 切换到策略模式 ★")
                    return await self._decide_strategy(elements, scene_desc)
            else:
                self._explore_streak = 0

        # 3. 当前帧里有未探索的 → 但知识图谱里没有 → 优先选 button 角色
        for e in elements:
            if e.get("role") == "button":
                print(f"[{ts()}] 探索(新场景): {e['label']}")
                return e
        # 选未知角色
        for e in elements:
            if e.get("role") == "unknown":
                print(f"[{ts()}] 探索(未知): {e['label']}")
                return e

        return None

    async def _decide_strategy(self, elements: list[dict], scene_desc: str) -> Optional[dict]:
        """策略模式：用知识图谱 + DeepSeek 做决策"""

        # 1. 获取结构化场景上下文
        context = self._kg.get_scene_context(scene_desc)

        # 2. 过滤掉已知的纯标签元素
        actionable = []
        for e in elements:
            label = e.get("label", "")
            scene = self._kg.find_scene(scene_desc)
            if scene and label in scene.elements:
                role = scene.elements[label].role
                if role == "label":
                    print(f"[{ts()}] 跳过标签: {label}")
                    continue
            actionable.append(e)

        if not actionable:
            print(f"[{ts()}] 无可操作元素")
            return None

        # 3. 构建 prompt
        elems_json = json.dumps([{
            "label": e.get("label"),
            "role": e.get("role", "?"),
        } for e in actionable], ensure_ascii=False)

        history = [h.get("label", "") for h in self._history[-5:]]

        prompt = f"""你是{self._game_name}玩家。

{context}

当前可见按钮：{elems_json}
最近操作：{history}

根据你的游戏知识，下一步应该点什么？只回复按钮上的文字。"""

        try:
            result = await self.brain_fn(prompt, self._game_name)
            text = result.strip()
            print(f"[{ts()}] AI策略: {text[:80]}")

            # 匹配
            for e in actionable:
                if e["label"] in text:
                    return e
            for e in actionable:
                if any(c in text for c in e["label"]):
                    return e

        except Exception as e:
            print(f"[{ts()}] 策略决策异常: {e}")

        # 兜底：优先 button
        for e in actionable:
            if e.get("role") == "button":
                return e
        return actionable[0] if actionable else None
