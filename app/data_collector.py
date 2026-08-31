"""
训练数据收集器 — 自动保存截图 + Qwen 标注，为 YOLO 训练准备数据

每帧: screenshot.png + 标注 annotation.json
目录: training_data/{game_name}/{step:06d}_{timestamp}.png
"""

import json
import time
import logging
from pathlib import Path
from datetime import datetime

logger = logging.getLogger(__name__)

# 用户数据目录（D 盘）
DATA_ROOT = Path("D:/hermes agent/game-companion/training_data")


class DataCollector:
    """自动收集训练数据。

    用法:
        collector = DataCollector("Balatro")
        # 每帧 Qwen 识别后调用
        collector.save(img_data, elements, scene, step, screen_size)
    """

    def __init__(self, game_name: str):
        self.game_name = game_name
        self.game_dir = DATA_ROOT / game_name
        self.game_dir.mkdir(parents=True, exist_ok=True)
        self._frames = 0
        self._dedup_hashes = set()  # 去重：避免存相同画面
        logger.info(f"训练数据收集器启动: {self.game_dir}")

    def save(self, img_data: bytes, elements: list, scene: str,
             step: int, screen_size: tuple) -> str | None:
        """保存一帧训练数据。去重跳过相同画面。

        Returns:
            保存的目录名，如果跳过则返回 None
        """
        import hashlib
        h = hashlib.md5(img_data[:5000]).hexdigest()
        if h in self._dedup_hashes:
            return None
        self._dedup_hashes.add(h)

        # 限制集合大小
        if len(self._dedup_hashes) > 5000:
            self._dedup_hashes.clear()

        self._frames += 1
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        frame_name = f"{self._frames:06d}_{ts}"

        # 保存截图
        png_path = self.game_dir / f"{frame_name}.png"
        with open(png_path, "wb") as f:
            f.write(img_data)

        # 保存标注（YOLO 格式 + 原始标注）
        sw, sh = screen_size
        yolo_boxes = []
        for e in elements:
            label = e.get("label", "")
            x = e.get("x", 0)
            y = e.get("y", 0)
            w = e.get("w", 0.05)  # 默认宽度 5%
            h = e.get("h", 0.03)  # 默认高度 3%

            # YOLO 格式: class_id center_x center_y width height（归一化）
            box = {
                "class": label,
                "x_center": x,
                "y_center": y,
                "width": w,
                "height": h,
                "confidence": 1.0,  # Qwen 标注视为 ground truth
            }
            yolo_boxes.append(box)

        annotation = {
            "file": f"{frame_name}.png",
            "game": self.game_name,
            "scene": scene,
            "step": step,
            "timestamp": ts,
            "screen_width": sw,
            "screen_height": sh,
            "elements": yolo_boxes,
            "source": "qwen-vl",  # 标注来源
        }

        json_path = self.game_dir / f"{frame_name}.json"
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(annotation, f, ensure_ascii=False, indent=2)

        return frame_name

    @property
    def stats(self) -> dict:
        """返回收集统计"""
        png_count = len(list(self.game_dir.glob("*.png")))
        return {
            "game": self.game_name,
            "frames_collected": self._frames,
            "png_files": png_count,
            "directory": str(self.game_dir),
        }

    def get_class_names(self) -> list[str]:
        """从已收集数据中提取所有 label 类别"""
        classes = set()
        for json_file in self.game_dir.glob("*.json"):
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
                for e in data.get("elements", []):
                    classes.add(e.get("class", ""))
            except Exception:
                pass
        return sorted(classes)

    def export_yolo_dataset(self, output_dir: str = None, train_ratio: float = 0.85):
        """导出 YOLO 格式训练集。

        生成:
            dataset/
            ├── data.yaml        # YOLO 配置
            ├── images/
            │   ├── train/       # 训练图片（软链接或复制）
            │   └── val/         # 验证图片
            └── labels/
                ├── train/       # YOLO 标注 .txt
                └── val/

        Args:
            output_dir: 输出目录，默认 training_data/{game}_yolo/
            train_ratio: 训练集比例
        """
        if output_dir is None:
            output_dir = DATA_ROOT / f"{self.game_name}_yolo"
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        # 收集所有帧
        png_files = sorted(self.game_dir.glob("*.png"))
        if not png_files:
            logger.warning("没有训练数据可导出")
            return None

        # 获取类别
        class_names = self.get_class_names()
        class_map = {name: i for i, name in enumerate(class_names)}

        # 划分训练/验证集
        import random
        random.seed(42)
        random.shuffle(png_files)
        split = int(len(png_files) * train_ratio)
        train_files = png_files[:split]
        val_files = png_files[split:]

        # 创建目录
        for d in ["images/train", "images/val", "labels/train", "labels/val"]:
            (output_dir / d).mkdir(parents=True, exist_ok=True)

        # 转换函数
        def convert(files, subset):
            for png in files:
                json_path = png.with_suffix(".json")
                if not json_path.exists():
                    continue

                # 复制图片
                import shutil
                dst_img = output_dir / "images" / subset / png.name
                shutil.copy2(png, dst_img)

                # 生成 YOLO 标注
                data = json.loads(json_path.read_text(encoding="utf-8"))
                sw = data.get("screen_width", 1920)
                sh_ = data.get("screen_height", 1080)
                lines = []
                for e in data.get("elements", []):
                    cls_name = e.get("class", "")
                    if cls_name not in class_map:
                        continue
                    cls_id = class_map[cls_name]
                    # YOLO: class_id cx cy w h（归一化）
                    cx = e.get("x_center", 0.5)
                    cy = e.get("y_center", 0.5)
                    w = e.get("width", 0.05)
                    h = e.get("height", 0.03)
                    lines.append(f"{cls_id} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}")

                lbl_path = output_dir / "labels" / subset / (png.stem + ".txt")
                lbl_path.write_text("\n".join(lines))

            logger.info(f"  转换完成: {subset} {len(files)} 帧")

        convert(train_files, "train")
        convert(val_files, "val")

        # 生成 data.yaml
        yaml_content = f"""# YOLO 训练配置 — 自动生成
# 游戏: {self.game_name}
# 生成时间: {datetime.now().isoformat()}

path: {output_dir.as_posix()}
train: images/train
val: images/val

nc: {len(class_names)}
names: {class_names}
"""
        yaml_path = output_dir / "data.yaml"
        yaml_path.write_text(yaml_content)

        logger.info(f"YOLO 数据集导出完成: {output_dir}")
        logger.info(f"  训练: {len(train_files)} 帧, 验证: {len(val_files)} 帧")
        logger.info(f"  类别({len(class_names)}): {class_names}")

        return {
            "output_dir": str(output_dir),
            "yaml_path": str(yaml_path),
            "train_count": len(train_files),
            "val_count": len(val_files),
            "class_count": len(class_names),
            "classes": class_names,
        }
