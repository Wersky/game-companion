#!/usr/bin/env python3
"""
YOLO 训练脚本 — 从收集的训练数据训练 UI 元素检测模型

用法:
    python train_yolo.py Balatro                    # 训练 Balatro 模型
    python train_yolo.py Balatro --epochs 100       # 自定义轮数
    python train_yolo.py Balatro --model yolov8n     # 选择模型大小
    python train_yolo.py --list                      # 列出已收集数据的游戏
    python train_yolo.py Balatro --test              # 测试已有模型

模型选型:
    yolov8n: 6MB,  ~15ms (nano, 最快)
    yolov8s: 22MB, ~25ms (small, 推荐)
    yolov8m: 52MB, ~45ms (medium)
    yolov11n: 5MB, ~12ms (最新 nano)
    yolov11s: 19MB, ~22ms (最新 small)
"""

import sys
import argparse
from pathlib import Path

# 添加项目路径
sys.path.insert(0, str(Path(__file__).parent))

from app.data_collector import DataCollector, DATA_ROOT


def list_games():
    """列出所有已收集训练数据的游戏"""
    games = []
    for d in sorted(DATA_ROOT.iterdir()):
        if d.is_dir() and not d.name.endswith("_yolo"):
            png_count = len(list(d.glob("*.png")))
            json_count = len(list(d.glob("*.json")))
            if png_count > 0:
                games.append((d.name, png_count, json_count))

    if not games:
        print("没有找到训练数据。请先运行 Game Companion 收集数据。")
        print(f"数据目录: {DATA_ROOT}")
        return

    print(f"\n已收集训练数据的游戏 ({DATA_ROOT}):")
    print("-" * 50)
    for name, png, jsn in games:
        print(f"  {name:20s}  {png:5d} 截图  {jsn:5d} 标注")
    print("-" * 50)


def export_dataset(game_name: str):
    """导出 YOLO 格式数据集"""
    collector = DataCollector(game_name)
    classes = collector.get_class_names()
    if not classes:
        print(f"[!] {game_name}: 没有找到标注数据")
        return None

    print(f"\n[导出] {game_name}")
    print(f"  类别 ({len(classes)}): {classes}")

    result = collector.export_yolo_dataset()
    if result:
        print(f"\n[完成] 数据集已导出到: {result['output_dir']}")
        print(f"  YAML 配置: {result['yaml_path']}")
        print(f"  训练集: {result['train_count']} 帧")
        print(f"  验证集: {result['val_count']} 帧")
    return result


def train_model(game_name: str, model_size: str = "yolov8s", epochs: int = 100,
                device: str = "cuda", resume: bool = False):
    """训练 YOLO 模型"""
    try:
        from ultralytics import YOLO
    except ImportError:
        print("[!] 请先安装 ultralytics: pip install ultralytics")
        sys.exit(1)

    # 1. 导出数据集
    result = export_dataset(game_name)
    if result is None:
        print(f"[!] {game_name}: 请先收集训练数据（启动 Game Companion，玩游戏即可自动收集）")
        sys.exit(1)

    yaml_path = result["yaml_path"]
    if not Path(yaml_path).exists():
        print(f"[!] 数据配置文件不存在: {yaml_path}")
        sys.exit(1)

    # 2. 训练
    model_dir = Path("D:/hermes agent/game-companion/models")
    model_dir.mkdir(parents=True, exist_ok=True)
    output_name = f"yolo_{game_name.lower()}"

    print(f"\n[训练] {game_name}")
    print(f"  模型: {model_size}")
    print(f"  轮数: {epochs}")
    print(f"  设备: {device}")
    print(f"  数据: {yaml_path}")
    print(f"  类别: {result['class_count']} 个")

    # 加载预训练模型
    model = YOLO(f"{model_size}.pt")

    # 训练
    results = model.train(
        data=yaml_path,
        epochs=epochs,
        imgsz=640,
        batch=16,
        device=device,
        workers=2,
        project=str(model_dir),
        name=output_name,
        exist_ok=True,
        resume=resume,
        patience=20,         # 早停：20 轮无改进则停止
        save=True,
        save_period=10,      # 每 10 轮保存一次
        val=True,
        plots=True,
        verbose=True,
    )

    # 3. 保存最终模型 + 类别映射
    import shutil
    import json

    best_pt = Path(results.save_dir) / "weights" / "best.pt"
    final_pt = model_dir / f"yolo_{game_name.lower()}.pt"

    if best_pt.exists():
        shutil.copy2(best_pt, final_pt)
        print(f"\n[完成] 模型已保存: {final_pt}")
    else:
        # 尝试其他路径
        alt = Path(results.save_dir) / "best.pt"
        if alt.exists():
            shutil.copy2(alt, final_pt)
            print(f"\n[完成] 模型已保存: {final_pt}")
        else:
            print(f"\n[!] 未找到最佳模型文件，请检查: {results.save_dir}")

    # 保存类别映射
    classes_path = model_dir / f"yolo_{game_name.lower()}.classes.json"
    classes_path.write_text(json.dumps(result["classes"], ensure_ascii=False))
    print(f"  类别映射: {classes_path}")

    # 4. 训练摘要
    print(f"\n[摘要]")
    try:
        print(f"  mAP50: {results.results_dict.get('metrics/mAP50(B)', 'N/A')}")
        print(f"  mAP50-95: {results.results_dict.get('metrics/mAP50-95(B)', 'N/A')}")
    except Exception:
        pass
    print(f"  训练结果: {results.save_dir}")


def test_model(game_name: str, image_path: str = None):
    """测试已有模型"""
    from app.yolo_detector import YOLODetector, MODEL_DIR

    model_path = MODEL_DIR / f"yolo_{game_name.lower()}.pt"
    if not model_path.exists():
        print(f"[!] 模型不存在: {model_path}")
        print("  请先运行训练: python train_yolo.py {game_name}")
        return

    detector = YOLODetector(game_name, str(model_path))
    if not detector.load():
        return

    print(f"\n[测试] {game_name}")
    print(f"  模型: {model_path}")
    print(f"  设备: {detector.device}")
    print(f"  类别: {detector._class_names}")

    # 预热
    detector.warmup()

    if image_path:
        # 测试指定图片
        with open(image_path, "rb") as f:
            img_data = f.read()
        import time
        t0 = time.time()
        elements = detector.detect(img_data)
        elapsed = (time.time() - t0) * 1000

        print(f"\n  图片: {image_path}")
        print(f"  耗时: {elapsed:.1f}ms")
        print(f"  检测到 {len(elements)} 个元素:")
        for e in elements:
            print(f"    {e['label']:15s} conf={e['confidence']:.2f}  "
                  f"pos=({e['x']:.3f},{e['y']:.3f}) size=({e['w']:.3f},{e['h']:.3f})")

    else:
        # 从训练数据目录随机取一张测试
        from app.data_collector import DATA_ROOT
        data_dir = DATA_ROOT / game_name
        pngs = list(data_dir.glob("*.png"))
        if not pngs:
            print(f"[!] 没有测试图片: {data_dir}")
            return

        import random
        test_img = random.choice(pngs)
        with open(test_img, "rb") as f:
            img_data = f.read()

        import time
        t0 = time.time()
        elements = detector.detect(img_data)
        elapsed = (time.time() - t0) * 1000

        print(f"\n  测试图片: {test_img.name}")
        print(f"  耗时: {elapsed:.1f}ms")
        print(f"  检测到 {len(elements)} 个元素:")
        for e in elements:
            print(f"    {e['label']:15s} conf={e['confidence']:.2f}  "
                  f"pos=({e['x']:.3f},{e['y']:.3f}) size=({e['w']:.3f},{e['h']:.3f})")


def main():
    parser = argparse.ArgumentParser(
        description="YOLO UI 元素检测模型训练工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("game", nargs="?", help="游戏名称")
    parser.add_argument("--model", default="yolov8s",
                        choices=["yolov8n", "yolov8s", "yolov8m", "yolov11n", "yolov11s"],
                        help="模型大小 (default: yolov8s)")
    parser.add_argument("--epochs", type=int, default=100, help="训练轮数 (default: 100)")
    parser.add_argument("--device", default="cuda", choices=["cuda", "cpu"],
                        help="训练设备 (default: cuda)")
    parser.add_argument("--resume", action="store_true", help="续训")
    parser.add_argument("--list", action="store_true", help="列出已收集数据的游戏")
    parser.add_argument("--test", action="store_true", help="测试已有模型")
    parser.add_argument("--image", help="指定测试图片路径")
    parser.add_argument("--export-only", action="store_true", help="仅导出数据集，不训练")

    args = parser.parse_args()

    if args.list:
        list_games()
        return

    if args.game is None:
        parser.print_help()
        return

    if args.test:
        test_model(args.game, args.image)
        return

    if args.export_only:
        export_dataset(args.game)
        return

    train_model(args.game, args.model, args.epochs, args.device, args.resume)


if __name__ == "__main__":
    main()
