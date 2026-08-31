"""
YOLO 本地 UI 元素检测器 — 替代 Qwen-VL 做实时检测

架构:
  优先用本地 YOLO (50ms GPU / 200ms CPU)
  YOLO 置信度 < 阈值时回退 Qwen-VL
  Qwen 的结果自动保存为训练数据 → 持续改进 YOLO

依赖: ultralytics (YOLOv8/v11)
"""

import time
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

MODEL_DIR = Path("D:/hermes agent/game-companion/models")
MODEL_DIR.mkdir(parents=True, exist_ok=True)


class YOLODetector:
    """本地 YOLO 检测器 — 检测游戏截图中的 UI 元素。

    用法:
        detector = YOLODetector("Balatro")
        elements = detector.detect(image_data)  # → [{label, x, y, w, h, confidence}]
    """

    def __init__(self, game_name: str, model_path: str = None,
                 confidence_threshold: float = 0.35,
                 device: str = "cuda"):
        """
        Args:
            game_name: 游戏名，用于自动查找模型文件
            model_path: 模型路径，默认 models/yolo_{game_name}.pt
            confidence_threshold: 检测置信度阈值
            device: 'cuda' 或 'cpu'
        """
        self.game_name = game_name
        self.confidence_threshold = confidence_threshold
        self.device = device if device else "cuda"
        self._model = None
        self._class_names = []
        self._loaded = False
        self._stats = {"detections": 0, "avg_time_ms": 0, "errors": 0}

        # 模型路径
        if model_path:
            self.model_path = Path(model_path)
        else:
            self.model_path = MODEL_DIR / f"yolo_{game_name.lower()}.pt"

        # 类别映射路径
        self.classes_path = self.model_path.with_suffix(".classes.json")

        logger.info(f"YOLO 检测器初始化: {game_name}")
        logger.info(f"  模型路径: {self.model_path}")
        logger.info(f"  设备: {self.device}")

    @property
    def is_available(self) -> bool:
        """检查是否有可用的模型"""
        return self.model_path.exists()

    def load(self) -> bool:
        """加载 YOLO 模型"""
        if self._loaded and self._model is not None:
            return True

        if not self.model_path.exists():
            logger.warning(f"模型文件不存在: {self.model_path}")
            return False

        try:
            from ultralytics import YOLO
            self._model = YOLO(str(self.model_path))
            self._model.to(self.device)

            # 加载类别名
            if self.classes_path.exists():
                import json
                self._class_names = json.loads(self.classes_path.read_text())
                logger.info(f"  类别({len(self._class_names)}): {self._class_names}")

            self._loaded = True
            logger.info(f"YOLO 模型加载成功: {self.model_path}")
            return True

        except ImportError:
            logger.error("ultralytics 未安装，请运行: pip install ultralytics")
            return False
        except Exception as e:
            logger.error(f"YOLO 模型加载失败: {e}")
            self._stats["errors"] += 1
            return False

    def detect(self, img_data: bytes, return_native: bool = False) -> list[dict]:
        """检测截图中的 UI 元素。

        Args:
            img_data: PNG/JPEG 图片字节数据
            return_native: True 返回原始 YOLO 结果，False 返回标准 element dict

        Returns:
            [{label, x, y, w, h, confidence}, ...]
        """
        if not self._loaded:
            if not self.load():
                return []

        try:
            t0 = time.time()

            # YOLO 推理
            results = self._model(
                img_data,
                conf=self.confidence_threshold,
                device=self.device,
                verbose=False,
            )

            elapsed_ms = (time.time() - t0) * 1000
            self._stats["detections"] += 1
            # 滑动平均
            self._stats["avg_time_ms"] = (
                self._stats["avg_time_ms"] * 0.9 + elapsed_ms * 0.1
            )

            if not results or len(results) == 0:
                return []

            result = results[0]
            if return_native:
                return result

            # 转换为标准 element 格式
            elements = []
            if result.boxes is not None:
                boxes = result.boxes
                for i in range(len(boxes)):
                    cls_id = int(boxes.cls[i].item())
                    conf = float(boxes.conf[i].item())
                    xywh = boxes.xywhn[i].tolist()  # 归一化坐标

                    label = self._class_names[cls_id] if cls_id < len(self._class_names) else f"class_{cls_id}"

                    elements.append({
                        "label": label,
                        "x": round(xywh[0], 4),      # 中心 x（归一化）
                        "y": round(xywh[1], 4),      # 中心 y
                        "w": round(xywh[2], 4),      # 宽度
                        "h": round(xywh[3], 4),      # 高度
                        "confidence": round(conf, 3),
                        "source": "yolo",
                    })

            return elements

        except Exception as e:
            logger.error(f"YOLO 检测异常: {e}")
            self._stats["errors"] += 1
            return []

    def detect_hybrid(self, img_data: bytes, qwen_fn) -> tuple[list[dict], bool]:
        """混合检测：YOLO 优先，低置信时回退 Qwen。

        Returns:
            (elements, used_qwen): 元素列表 + 是否使用了 Qwen
        """
        # 1. YOLO 快速检测
        yolo_elements = self.detect(img_data)
        if not yolo_elements:
            # YOLO 没检测到任何东西 → 可能是新场景 → 用 Qwen
            logger.info("YOLO 无检测结果，回退 Qwen")
            return [], False  # 由调用方决定是否调 Qwen

        # 2. 检查平均置信度
        avg_conf = sum(e.get("confidence", 0) for e in yolo_elements) / len(yolo_elements)
        if avg_conf < 0.5:
            # 置信度偏低 → 用 Qwen 补充
            logger.info(f"YOLO 置信度偏低 ({avg_conf:.2f})，建议回退 Qwen")
            return yolo_elements, False  # 仍返回 YOLO 结果，标记需要 Qwen

        return yolo_elements, False

    @property
    def stats(self) -> dict:
        """检测统计"""
        return {
            "model": str(self.model_path),
            "loaded": self._loaded,
            "device": self.device,
            "classes": len(self._class_names),
            **self._stats,
        }

    def warmup(self):
        """预热模型（首次推理通常较慢）"""
        if not self._loaded:
            self.load()
        if self._model:
            import numpy as np
            dummy = np.zeros((640, 640, 3), dtype=np.uint8)
            self._model(dummy, verbose=False)
            logger.info("YOLO 预热完成")


# ── 便捷函数 ──

def create_detector(game_name: str, **kwargs) -> YOLODetector:
    """创建检测器，自动处理模型不存在的情况"""
    detector = YOLODetector(game_name, **kwargs)
    if detector.is_available:
        detector.load()
    return detector


def check_model_exists(game_name: str) -> bool:
    """检查是否有对应游戏的训练模型"""
    path = MODEL_DIR / f"yolo_{game_name.lower()}.pt"
    return path.exists()
