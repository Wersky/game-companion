"""
AutoPlay 引擎 v4 — 置信度衰减（模拟人脑 UI 交互信念）
"""

import asyncio
import time
import math
import json
import re
import logging
from typing import Optional
from dataclasses import dataclass
from datetime import datetime

# ── 信念状态：模拟人脑对 UI 元素"可交互性"的概率判断 ──
@dataclass
class BeliefState:
    """每个 UI 元素的心理模型。

    人脑判断按钮能不能点，不是一个开关，而是一个概率：
      0.8 = "我几乎确定它能点"
      0.3 = "可能是按钮，可能不是"
      0.05 = "上次点没用，但万一变了呢..."
    """
    label: str
    confidence: float = 0.5         # 0~1，可交互的置信度
    successes: int = 0
    failures: int = 0
    last_seen: float = 0.0         # 上次出现的时间戳
    last_clicked: float = 0.0
    scene: str = ""                # 记录时的画面场景

    def decay(self, now: float):
        """时间衰减 — 每 1 分钟，置信度衰减 2%"""
        elapsed_min = (now - self.last_seen) / 60.0
        self.confidence *= 0.98 ** max(elapsed_min, 0)
        self.last_seen = now

    def penalize(self, now: float):
        """点失败了：大幅降置信度，保留 0.05 的最小探索概率"""
        self.failures += 1
        self.confidence = max(0.05, self.confidence - 0.4)
        self.last_clicked = now

    def reward(self, now: float):
        """点成功了：大幅提升，上限 1.0"""
        self.successes += 1
        self.confidence = min(1.0, self.confidence + 0.3)
        self.last_clicked = now

    def context_shift(self, intensity: float = 0.5):
        """画面变化：按变化强度降低置信度。

        变化越大降越多——人脑也会在场景切换后重新评估。
        但已知的好按钮 (confidence > 0.8) 降得少，保留记忆。
        从未被点击过的按钮不受场景切换影响——它可能只是还没机会被点。
        """
        if self.successes == 0 and self.failures == 0:
            return  # 从未试过的按钮，不因场景切换而降级
        factor = 1.0 - intensity * (0.3 if self.confidence > 0.8 else 0.6)
        self.confidence = max(0.05, self.confidence * factor)

    @property
    def summary(self) -> str:
        """单行摘要：label conf=0.85 s=3 f=1"""
        return f"{self.label} conf={self.confidence:.2f} s={self.successes} f={self.failures}"


from app.data_collector import DataCollector
from app.yolo_detector import YOLODetector

logger = logging.getLogger(__name__)

def ts():
    return datetime.now().strftime("%H:%M:%S")


class AutoPlayEngine:
    """AutoPlay 引擎 v4 — 置信度衰减系统"""

    # ── 阈值常量 ──
    FILTER_THRESHOLD = 0.15      # 置信度低于此值的元素被过滤
    NEW_ELEMENT_CONF = 0.50      # 新发现元素的初始置信度

    def __init__(self, vision_fn, brain_fn):
        self.vision_fn = vision_fn
        self.brain_fn = brain_fn
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._screen_w = 1920
        self._screen_h = 1080
        self._actions = 0
        self._memory = {}
        self._history = []
        self._step = 0
        self._beliefs = {}        # label → BeliefState
        self._last_status = {}
        self._status_cb = None
        self._last_scene = ""     # 上一帧的场景描述，用于检测场景切换
        self._collector = None    # 训练数据收集器
        self._yolo = None         # 本地 YOLO 检测器
        self._yolo_mode = False

        # 硬编码黑名单：这些词条在任何游戏中都不会是按钮
        self._never_click = {
            "跳过", "Skip", "SKIP",           # 教程跳过按钮
        }
        # 自动学习的永久封禁：同标签失败 N 次后永不再点
        self._perma_ban = set()
        self._fail_count = {}   # label → 累计失败次数
        self.PERMA_BAN_THRESHOLD = 3  # 失败 3 次永久封禁

        # 循环检测：同一场景反复出现 → 强制探索
        self._scene_history = []    # 最近 8 个场景名
        self._stuck_count = 0       # 当前循环计数
        self._stuck_scenes = set()  # 循环中的场景对

    def on_status(self, cb):
        """回调：推送状态到前端"""
        self._status_cb = cb

    def _push(self, **kw):
        self._last_status = {
            "step": self._step,
            "actions": self._actions,
            "memory_count": len(self._memory),
            "belief_count": len(self._beliefs),
            "history": [h.get("label","") for h in self._history[-5:]],
            "time": ts(),
            **kw,
        }
        if self._status_cb:
            try:
                self._status_cb(self._last_status)
            except Exception:
                pass

    # ── 置信度核心方法 ──

    def _belief_key(self, element: dict) -> str:
        """生成信念键：只用 label。坐标抖动会导致同一按钮被当成新元素。"""
        return element.get("label", "?")

    def _get_or_create_belief(self, element: dict, now: float) -> BeliefState:
        """获取已有的信念，没有就创建新的"""
        key = self._belief_key(element)
        if key not in self._beliefs:
            label = element.get("label", "?")
            self._beliefs[key] = BeliefState(label=label, confidence=self.NEW_ELEMENT_CONF,
                                             last_seen=now)  # ← 设为当前时间，避免衰减归零
            return self._beliefs[key]
        b = self._beliefs[key]
        b.decay(now)  # 已存在的信念才需要衰减
        return b

    def _filter_elements(self, elements: list, now: float, scene: str = "") -> list:
        """按置信度过滤元素 + 场景切换检测 + 黑名单"""
        # 检测场景是否变了
        if self._last_scene and scene and scene != self._last_scene:
            intensity = 0.7  # 场景切换：较大变化强度
            for b in self._beliefs.values():
                b.context_shift(intensity)
            print(f"[{ts()}] 场景切换: {self._last_scene} → {scene}（信念重置）")
        self._last_scene = scene

        filtered = []
        skipped = []
        banned = []
        for e in elements:
            label = e.get("label", "")
            # 硬编码黑名单：教程跳过等（子串匹配）
            if any(nc in label for nc in self._never_click):
                banned.append(f"{label}(永不点)")
                continue
            # 自动学习永久封禁：失败太多次
            if label in self._perma_ban:
                banned.append(f"{label}(已封禁)")
                continue
            # 信念过滤
            b = self._get_or_create_belief(e, now)
            if b.confidence >= self.FILTER_THRESHOLD:
                filtered.append(e)
            else:
                skipped.append(f"{b.label}({b.confidence:.2f})")

        if banned:
            print(f"[{ts()}] 黑名单 {len(banned)} 个: {', '.join(banned[:5])}")
        if skipped:
            print(f"[{ts()}] 过滤 {len(skipped)} 个低置信度: {', '.join(skipped[:5])}")

        return filtered

    def _apply_belief(self, element: dict, success: bool, now: float):
        """点击后更新信念 + 自动学习永久封禁"""
        key = self._belief_key(element)
        label = element.get("label", "?")
        b = self._beliefs.get(key)
        if b is None:
            b = BeliefState(label=label)
            self._beliefs[key] = b
        old_conf = b.confidence
        if success:
            b.reward(now)
            self._fail_count[label] = 0  # 成功则重置失败计数
            print(f"[{ts()}] 信念↑: {b.label} {old_conf:.2f}→{b.confidence:.2f}")
        else:
            b.penalize(now)
            # 累计失败次数
            self._fail_count[label] = self._fail_count.get(label, 0) + 1
            fc = self._fail_count[label]
            print(f"[{ts()}] 信念↓: {b.label} {old_conf:.2f}→{b.confidence:.2f} (失败{fc}次)")
            # 失败达到阈值 → 永久封禁
            if fc >= self.PERMA_BAN_THRESHOLD and label not in self._perma_ban:
                self._perma_ban.add(label)
                print(f"[{ts()}] 永久封禁: {label} (连续失败{fc}次)")

    def _decay_all(self, now: float):
        """定期衰减所有信念"""
        for b in self._beliefs.values():
            b.decay(now)

    async def start(self, game_name: str = "Balatro"):
        if self._running:
            return
        self._game_name = game_name
        self._running = True
        self._actions = 0
        self._step = 0
        self._memory = {}
        self._history = []
        self._beliefs = {}
        self._last_scene = ""
        self._perma_ban = set()
        self._fail_count = {}
        self._scene_history = []
        self._stuck_count = 0
        self._stuck_scenes = set()
        from app.memory import GameMemory
        self._mem = GameMemory(game_name)

        # 启动训练数据收集器
        self._collector = DataCollector(game_name)

        # 尝试加载本地 YOLO 检测器
        self._yolo = YOLODetector(game_name)
        if self._yolo.is_available:
            if self._yolo.load():
                print(f"[{ts()}] YOLO 本地检测器已就绪: {self._yolo.model_path}")
                self._yolo_mode = True
            else:
                self._yolo_mode = False
        else:
            print(f"[{ts()}] 未找到 YOLO 模型，纯 Qwen 模式（自动收集训练数据中）")
            self._yolo_mode = False

        # 启动对局追踪
        from app.run_tracker import RunTracker
        self._run = RunTracker(game_name)

        import pyautogui
        self._screen_w, self._screen_h = pyautogui.size()
        print(f"[{ts()}] AutoPlay v4 启动 {self._screen_w}x{self._screen_h}")
        self._push(status="started")

        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try: await self._task
            except asyncio.CancelledError: pass

        # 输出信念统计
        if self._beliefs:
            good = [b for b in self._beliefs.values() if b.confidence > 0.7]
            bad = [b for b in self._beliefs.values() if b.confidence < 0.2]
            print(f"[{ts()}] AutoPlay 停止（{self._actions}步, {len(self._memory)}记忆, "
                  f"{len(self._beliefs)}信念: {len(good)}高/{len(bad)}低）")
        else:
            print(f"[{ts()}] AutoPlay 停止（{self._actions}步）")

        # 输出数据收集统计
        if self._collector:
            stats = self._collector.stats
            print(f"[{ts()}] 训练数据: {stats['frames_collected']} 帧 → {stats['directory']}")

        # 输出 YOLO 统计
        if self._yolo and self._yolo.is_available:
            ys = self._yolo.stats
            print(f"[{ts()}] YOLO: {ys['detections']}次检测, 平均{ys['avg_time_ms']:.0f}ms/次")
        self._push(status="stopped")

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
                t1 = time.time()
                img, _, _ = capture.capture(resize_width=640)
                cap_ms = int((time.time()-t1)*1000)

                # 变化检测
                h = hashlib.md5(img[:1000]).hexdigest()
                if h == last_img_hash:
                    await asyncio.sleep(0.3)
                    continue
                last_img_hash = h

                self._push(status="capture", step=s, capture_ms=cap_ms)

                # 2. 识图 → YOLO优先 → Qwen兜底 → 收集训练数据
                t2 = time.time()
                scene = ""
                used_qwen = False

                if self._yolo_mode and self._yolo and self._yolo.is_available:
                    # ── 路径 A: YOLO 本地检测 (50~200ms) ──
                    yolo_elements = self._yolo.detect(img)
                    if yolo_elements:
                        elements = yolo_elements
                        # YOLO 没有 scene 信息，用 last_scene 代替
                        scene = self._last_scene or "unknown"
                        yolo_ms = int((time.time()-t2)*1000)
                        labels = [e["label"][:10] for e in elements[:8]]
                        print(f"[{ts()}] YOLO检测: {len(elements)}个 → {labels} ({yolo_ms}ms)")
                        self._push(status="detect_yolo", step=s, count=len(elements),
                                   detect_ms=yolo_ms, mode="yolo")
                    else:
                        # YOLO 没检测到 → 回退 Qwen
                        print(f"[{ts()}] YOLO 无结果，回退 Qwen")
                        elements, scene = await self._find_elements(img)
                        used_qwen = True
                else:
                    # ── 路径 B: 纯 Qwen-VL (2~5s) ──
                    elements, scene = await self._find_elements(img)
                    used_qwen = True

                # 收集训练数据（Qwen 标注 → 存盘 → 未来训练 YOLO）
                if used_qwen and self._collector and elements:
                    frame_name = self._collector.save(
                        img, elements, scene, s,
                        (self._screen_w, self._screen_h)
                    )
                    if frame_name:
                        self._push(status="data_saved", step=s, frame=frame_name)

                vis_ms = int((time.time()-t2)*1000)

                # 置信度过滤（YOLO 和 Qwen 结果都经过信念系统）
                now = time.time()
                before = len(elements)
                elements = self._filter_elements(elements, now, scene)

                if not elements:
                    await asyncio.sleep(0.5)
                    continue

                # 3. 决策
                t3 = time.time()
                decision = await self._decide(elements, scene)
                dec_ms = int((time.time()-t3)*1000)

                if not decision:
                    await asyncio.sleep(0.3)
                    continue

                # 4. 点击 + 原地重试（假动作后不等待，立刻试下一个）
                MAX_RETRIES = 3
                clicked_this_frame = []
                real_click = False

                for retry in range(MAX_RETRIES):
                    t3 = time.time()
                    decision = await self._decide(elements, scene)
                    dec_ms = int((time.time()-t3)*1000)

                    if not decision:
                        break

                    label = decision.get("label", "?")
                    x, y = self._to_pixel(decision["x"], decision["y"])
                    total = cap_ms + vis_ms + dec_ms
                    tag = f"(重试{retry+1})" if retry > 0 else ""
                    print(f"[{ts()}] 步{s}{tag}: {label} ({x},{y}) [{cap_ms}+{vis_ms}+{dec_ms}={total}ms]")
                    pyautogui.moveTo(x, y, duration=0.1)
                    pyautogui.click()
                    self._actions += 1
                    self._history.append(decision)
                    self._run.record(label, scene, "")
                    clicked_this_frame.append(label)

                    # 两阶段成功检测
                    await asyncio.sleep(0.5)
                    img2, _, _ = capture.capture(resize_width=640)
                    h2 = hashlib.md5(img2[:2000]).hexdigest()
                    await asyncio.sleep(1.0)
                    img3, _, _ = capture.capture(resize_width=640)
                    h3 = hashlib.md5(img3[:2000]).hexdigest()

                    pre_hash = last_img_hash
                    real_progress = (h2 != pre_hash) and (h3 != h2)

                    if not real_progress and h2 != pre_hash:
                        print(f"[{ts()}] 假动作: {label} → 立刻重试其他按钮")
                        self._apply_belief(decision, False, time.time())
                        # 从候选列表中移除这个元素
                        elements = [e for e in elements if e.get("label") != label]
                        if not elements:
                            break
                        continue  # 重试下一个

                    elif not real_progress:
                        # 画面完全没变
                        self._apply_belief(decision, False, time.time())
                        elements = [e for e in elements if e.get("label") != label]
                        if not elements:
                            break
                        continue

                    # 真成功
                    self._apply_belief(decision, True, time.time())
                    last_img_hash = h3
                    real_click = True
                    self._push(status="click", step=s, label=label)
                    break

                if not real_click:
                    await asyncio.sleep(0.5)
                    continue

                # 检测游戏结束
                if label in ("退出", "Quit", "主菜单", "Main Menu"):
                    await self._end_run("quit")
                    break

                await asyncio.sleep(0.8)
                asyncio.create_task(self._learn_async(img, decision))
                asyncio.create_task(self._check_game_over())

            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[{ts()}] 步{s} 异常: {e}")
                await asyncio.sleep(0.5)

    async def _find_elements(self, img_data: bytes) -> list:
        known = ""
        if self._memory:
            known = f"\n已知位置：{json.dumps(self._memory, ensure_ascii=False)}"

        prompt = f"""分析这张游戏截图。

1. 先描述当前画面内容（一句话，10字以内）：这是在游戏的哪个界面/阶段？
2. 再列出所有可点击的按钮/UI元素。每个元素给出：按钮文字(label)、中心坐标(x,y)、宽高(w,h)

返回JSON格式：
{{"scene":"画面描述","elements":[{{"label":"按钮文字","x":0.5,"y":0.3,"w":0.1,"h":0.05}}]}}

x/w相对于画面宽度(0~1)，y/h相对于画面高度(0~1)。
w和h是元素的宽度和高度占画面的比例。如果不确定，给w=0.08,h=0.04。
如果没有按钮返回{{"scene":"","elements":[]}}。
只返回JSON。"""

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

            # 解析 {scene, elements}
            m = re.search(r'\{.*\}', text, re.DOTALL)
            if m:
                try:
                    data = json.loads(m.group(0))
                    scene = data.get("scene", "")
                    elements = data.get("elements", [])
                    if isinstance(elements, list) and elements:
                        labels = [e.get("label","")[:10] for e in elements[:8]]
                        print(f"[{ts()}] 画面: {scene}")
                        print(f"[{ts()}] 按钮: {len(elements)}个 → {labels}")
                        return elements, scene
                except json.JSONDecodeError as e:
                    print(f"[{ts()}] JSON解析失败: {e} <- {text[:100]}")

            # fallback: old format
            m2 = re.search(r'\[.*\]', text, re.DOTALL)
            if m2:
                try:
                    data = json.loads(m2.group(0))
                    if isinstance(data, list):
                        return data, ""
                except json.JSONDecodeError:
                    pass

            print(f"[{ts()}] 识图解析失败: {text[:120]}")
            return [], ""
        except Exception as e:
            print(f"[{ts()}] 识图异常: {e}")
            return [], ""

    async def _decide(self, elements: list, scene: str = "") -> Optional[dict]:
        """AI 决策：画面上下文 + 按钮列表 → 选最佳操作"""
        if not elements:
            return None

        # ── 循环检测：同一组场景来回跳 → 强制探索 ──
        if scene:
            self._scene_history.append(scene)
            if len(self._scene_history) > 6:
                self._scene_history.pop(0)

            # 检测 A→B→A→B 反弹模式
            if len(self._scene_history) >= 4:
                last4 = self._scene_history[-4:]
                if last4[0] == last4[2] and last4[1] == last4[3] and last4[0] != last4[1]:
                    self._stuck_count += 1
                    print(f"[{ts()}] 循环检测: {last4[0]} ↔ {last4[1]} (第{self._stuck_count}轮)")
                else:
                    self._stuck_count = max(0, self._stuck_count - 1)

        # ── 规则 0: 通用高优先级 ──
        # "选择/确定/下一个" 是通用推进按钮，任何界面都优先
        # "下一个/继续" + "跳过" 同时出现 → 教程场景
        PRIORITY_KEYWORDS = ("下一个", "继续", "选择", "确定", "Next", "Continue", "Select", "OK", "下一步", "知道了", "明白")
        # 短关键词（≤3字）必须精确匹配或元素名很短，避免 "选择" 匹配 "选择小盲注来开始回合"
        SHORT_KW = {"选择", "确定", "OK", "Select"}
        SKIP_LABELS = {"跳过", "Skip", "SKIP", "跳过教程"}

        labels = {e.get("label", "") for e in elements}
        has_next = any(any(nk.lower() in lbl.lower() for nk in PRIORITY_KEYWORDS) for lbl in labels)
        has_skip = any(any(sk in lbl for sk in SKIP_LABELS) for lbl in labels)  # 子串匹配

        # 教程特征: scene 含关键词，或 "下一个"+"跳过" 同时出现
        is_tutorial = (
            any(kw in scene for kw in ("教程", "教学", "tutorial", "Tutorial", "引导", "新手"))
            or (has_next and has_skip)  # ← 不依赖 scene 文字
        )

        if has_next:
            # 无论是否教程，"下一个"总是高优先（除非刚点过）
            recently_clicked = {h.get("label", "") for h in self._history[-2:]}
            for e in elements:
                label = e.get("label", "")
                if label in recently_clicked:
                    continue
                for nk in PRIORITY_KEYWORDS:
                    if nk in SHORT_KW:
                        # 短词必须精确匹配或元素名 ≤4 字
                        if label == nk or (len(label) <= 4 and nk.lower() in label.lower()):
                            tag = "教程优先" if is_tutorial else "通用优先"
                            print(f"[{ts()}] {tag}: {label}")
                            return e
                    elif nk.lower() in label.lower():
                        tag = "教程优先" if is_tutorial else "通用优先"
                        print(f"[{ts()}] {tag}: {label}")
                        return e

        if is_tutorial:
            # 教程中：移除所有跳过类按钮（子串匹配）
            non_skip = [e for e in elements
                        if not any(sk in e.get("label", "") for sk in SKIP_LABELS)]
            if not non_skip:
                print(f"[{ts()}] 教程中只有跳过按钮，等待画面变化...")
                return None
            elements = non_skip

        # ── 强制探索：循环卡住时跳过 AI，选没点过的元素 ──
        if self._stuck_count >= 2:
            recently = {h.get("label", "") for h in self._history[-5:]}
            # 优先选没点过的
            fresh = [e for e in elements if e.get("label", "") not in recently]
            if fresh:
                # 选置信度最低的（可能是新选项，也可能是之前失败过的）
                fresh.sort(key=lambda e: self._beliefs.get(
                    self._belief_key(e), BeliefState(label="")
                ).confidence)
                pick = fresh[0]
                print(f"[{ts()}] 强制探索(循环{self._stuck_count}轮): {pick['label']}")
                self._stuck_count = 0  # 重置
                return pick
            else:
                # 所有都点过了 → 选最久没点的
                for h in reversed(self._history):
                    for e in elements:
                        if e.get("label") == h.get("label"):
                            print(f"[{ts()}] 强制探索(最久未点): {e['label']}")
                            self._stuck_count = 0
                            return e

        elems = json.dumps(elements, ensure_ascii=False)
        history = json.dumps([h.get("label","") for h in self._history[-5:]], ensure_ascii=False)
        from app.knowledge import load_knowledge
        knowledge = load_knowledge(self._game_name) or ""
        memory_text = self._mem.get_memory_prompt()

        # 注入经验
        from app.run_tracker import ExperienceDB
        db = ExperienceDB(self._game_name)
        exp_advice = db.get_advice(scene, elements)

        # 注入信念信息
        belief_hint = ""
        if self._beliefs:
            high = [b for b in self._beliefs.values() if b.confidence > 0.7]
            low = [b for b in self._beliefs.values() if b.confidence < 0.2]
            if low:
                belief_hint = f"\n历史低效按钮（谨慎选择）：{[b.label for b in low]}"

        prompt = f"""你是{self._game_name}玩家。当前画面：{scene}

屏幕按钮：{elems}
最近操作：{history}
{knowledge}
{memory_text}
{exp_advice}{belief_hint}

重要规则：
- 标签/标题/指示器（如小盲注、大盲注、底注、回合数等）不是按钮，不要选它们。
- 如果有"下一个/继续/Next"，优先点击推进游戏。
- 绝对不会点"跳过/Skip"。

根据当前场景，你需要点哪个按钮？只回复按钮上的文字，不要多余内容。
例如：开始游戏"""

        try:
            result = await self.brain_fn(prompt, self._game_name)
            text = result.strip()
            print(f"[{ts()}] AI选({scene}): {text[:60]}")

            for e in elements:
                if e["label"] in text:
                    print(f"[{ts()}] 匹配: {e['label']}")
                    return e

            for e in elements:
                if any(c in text for c in e["label"]):
                    print(f"[{ts()}] 模糊匹配: {e['label']}")
                    return e

        except Exception as e:
            print(f"[{ts()}] 决策异常: {e}")

        # 兜底
        priority = ["开始游戏","Play","New Game","继续","Continue","确定","OK"]
        for kw in priority:
            for e in elements:
                if kw.lower() in e.get("label","").lower():
                    print(f"[{ts()}] 兜底: {e['label']}")
                    return e

        clicked = {h.get("label","") for h in self._history[-10:]}
        for e in elements:
            if e.get("label") not in clicked:
                return e
        return elements[0] if elements else None

    async def _learn_async(self, before_img: bytes, decision: dict):
        """后台学习：不阻塞主循环"""
        try:
            from app.capture import CaptureEngine
            capture = CaptureEngine()
            await asyncio.sleep(1.5)
            after_img, _, _ = capture.capture(resize_width=640)
            await self._learn_from_result(before_img, after_img, decision)
            # 同时检查是否弹出教程
            asyncio.create_task(self._check_tutorial(after_img))
        except Exception:
            pass

    async def _check_tutorial(self, img_data: bytes):
        """检测教程弹窗，提取知识保存"""
        try:
            import base64
            from main import _make_api_fn, load_config
            config = load_config()
            vcfg = config.get("vision", {})
            pcfg = vcfg.get(vcfg.get("provider", "dashscope"), {})
            api = _make_api_fn(pcfg.get("api_base"), pcfg.get("api_key"), pcfg.get("model"))
            img_b64 = base64.b64encode(img_data).decode()

            result = await api([
                {"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
                    {"type": "text", "text": "这是游戏教程/提示吗？如果是，提取核心知识点（一句话，15字以内）。如果不是，回复'不是'。只回复一句话。"},
                ]},
            ], max_tokens=100, temperature=0.1)
            text = result.strip()

            if text and text != "不是" and len(text) > 2:
                print(f"[{ts()}] 教程: {text}")
                self._mem.remember_rule(text)
        except Exception:
            pass

    async def _learn_from_result(self, before_img, after_img, decision):
        label = decision.get("label", "")
        if not label:
            return
        try:
            b = await self.vision_fn(before_img, "用一句话描述这个画面（5字以内）")
            a = await self.vision_fn(after_img, "用一句话描述这个画面（5字以内）")
            if b != a:
                self._memory[label] = {"x":decision["x"],"y":decision["y"]}
                self._mem.remember_button(label, decision["x"], decision["y"], a)
                self._mem.remember_state(a)
                print(f"[{ts()}] 学习: {label} -> {a}")
        except Exception:
            pass

    async def _check_game_over(self):
        """检测游戏是否结束"""
        try:
            from app.capture import CaptureEngine
            capture = CaptureEngine()
            img, _, _ = capture.capture(resize_width=640)
            import base64
            from main import _make_api_fn, load_config
            config = load_config()
            vcfg = config.get("vision", {})
            pcfg = vcfg.get(vcfg.get("provider","dashscope"), {})
            api = _make_api_fn(pcfg.get("api_base"), pcfg.get("api_key"), pcfg.get("model"))
            img_b64 = base64.b64encode(img).decode()
            result = await api([
                {"role":"user","content":[
                    {"type":"image_url","image_url":{"url":f"data:image/png;base64,{img_b64}"}},
                    {"type":"text","text":"这是游戏结束画面吗？只回复 win/loss/playing"}
                ]},
            ], max_tokens=10, temperature=0.1)
            r = result.strip().lower()
            if r in ("win", "loss"):
                print(f"[{ts()}] 游戏结束: {r}")
                await self._end_run(r)
        except Exception:
            pass

    async def _end_run(self, outcome: str):
        """结束对局并复盘"""
        summary = self._run.end(outcome, self._actions)
        print(f"[{ts()}] {summary}")

    def _to_pixel(self, rx: float, ry: float) -> tuple:
        return int(rx * self._screen_w), int(ry * self._screen_h)
