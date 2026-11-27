"""
Smart Hotel Monitoring System - YOLO Fine-Tuning & Dataset Pipeline
====================================================================
Extracts, audits, and normalizes Kitchen Hygiene YOLO datasets (including
converting mixed polygon segmentation annotations into standard detection
bounding boxes), trains higher-accuracy YOLO architectures (e.g., yolo11s /
yolov8s), evaluates per-class metrics, exports OpenVINO/ONNX bundles, and
optionally deploys trained weights into the edge runtime.

Usage examples:
  1) Extract & clean D:\\KitchenHygiene.yolov8.zip only:
     python train_finetune.py --zip "D:\\KitchenHygiene.yolov8.zip" --prepare-only

  2) Train directly from cleaned dataset (GPU recommended):
     python train_finetune.py --data datasets/kitchen_hygiene/data.yaml --model yolo11s.pt --epochs 80 --deploy

  3) Evaluate current best.pt on a split:
     python train_finetune.py --data datasets/kitchen_hygiene/data.yaml --model best.pt --eval-only --split test
"""

import argparse
import json
import os
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent
os.environ.setdefault("YOLO_CONFIG_DIR", str(PROJECT_ROOT / ".yolo"))

# Default 9 classes in KitchenHygiene dataset & edge best.pt model
HYGIENE_CLASSES = [
    "apron",
    "cockroach",
    "gloves",
    "hairnet",
    "lizard",
    "no_apron",
    "no_gloves",
    "no_hairnet",
    "rat",
]
VIOLATION_CLASSES = ["cockroach", "lizard", "rat", "no_apron", "no_gloves", "no_hairnet"]


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _polygon_tokens_to_bbox(tokens: list[str]) -> tuple[int, float, float, float, float] | None:
    """Convert a single YOLO detection (5 tokens) or polygon (>5 tokens) row into a valid bbox row."""
    if len(tokens) < 5:
        return None
    try:
        cls_id = int(float(tokens[0]))
        coords = [float(v) for v in tokens[1:]]
    except ValueError:
        return None

    if len(tokens) == 5:
        xc, yc, w, h = coords
        x1 = _clamp01(xc - w / 2.0)
        y1 = _clamp01(yc - h / 2.0)
        x2 = _clamp01(xc + w / 2.0)
        y2 = _clamp01(yc + h / 2.0)
    else:
        if len(coords) % 2 != 0 or len(coords) < 6:
            return None
        xs = [_clamp01(coords[i]) for i in range(0, len(coords), 2)]
        ys = [_clamp01(coords[i + 1]) for i in range(0, len(coords), 2)]
        x1, x2 = min(xs), max(xs)
        y1, y2 = min(ys), max(ys)

    bw = x2 - x1
    bh = y2 - y1
    if bw <= 1e-6 or bh <= 1e-6:
        return None

    bxc = _clamp01((x1 + x2) / 2.0)
    byc = _clamp01((y1 + y2) / 2.0)
    bw = _clamp01(bw)
    bh = _clamp01(bh)
    return (cls_id, bxc, byc, bw, bh)


def normalize_yolo_labels(dataset_dir: Path, class_names: list[str] | None = None) -> dict:
    """
    Convert any polygon/mixed segmentation rows into standard 5-token YOLO
    detection boxes across train/valid/test label folders, and audit class counts.
    """
    stats = {
        "total_label_files": 0,
        "modified_files": 0,
        "mixed_files_fixed": 0,
        "boxes_kept": 0,
        "polygons_converted": 0,
        "duplicates_removed": 0,
        "invalid_rows_dropped": 0,
        "splits": {},
    }

    for split in ("train", "valid", "val", "test"):
        labels_dir = dataset_dir / split / "labels"
        if not labels_dir.is_dir():
            continue

        split_stats = {
            "files": 0,
            "boxes": 0,
            "polygons_converted": 0,
            "mixed_files_fixed": 0,
            "empty_files": 0,
            "class_counts": {},
        }

        for lbl_path in sorted(labels_dir.glob("*.txt")):
            stats["total_label_files"] += 1
            split_stats["files"] += 1

            raw_lines = [ln.strip() for ln in lbl_path.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
            has_box = False
            has_poly = False
            converted_rows: list[tuple[int, float, float, float, float]] = []
            seen_rows: set[tuple[int, int, int, int, int]] = set()
            file_changed = False

            for line in raw_lines:
                parts = line.split()
                if len(parts) == 5:
                    has_box = True
                elif len(parts) > 5:
                    has_poly = True
                    file_changed = True

                bbox = _polygon_tokens_to_bbox(parts)
                if bbox is None:
                    stats["invalid_rows_dropped"] += 1
                    file_changed = True
                    continue

                cls_id, xc, yc, w, h = bbox
                if class_names is not None and not (0 <= cls_id < len(class_names)):
                    stats["invalid_rows_dropped"] += 1
                    file_changed = True
                    continue

                if len(parts) > 5:
                    stats["polygons_converted"] += 1
                    split_stats["polygons_converted"] += 1
                else:
                    stats["boxes_kept"] += 1

                # Detect whether clamping changed an out-of-bounds box coordinate
                if len(parts) == 5:
                    orig = tuple(float(p) for p in parts[1:])
                    if any(abs(a - b) > 1e-6 for a, b in zip(orig, (xc, yc, w, h))):
                        file_changed = True

                dedup_key = (
                    cls_id,
                    round(xc * 10000),
                    round(yc * 10000),
                    round(w * 10000),
                    round(h * 10000),
                )
                if dedup_key in seen_rows:
                    stats["duplicates_removed"] += 1
                    file_changed = True
                    continue
                seen_rows.add(dedup_key)
                converted_rows.append(bbox)

            if has_box and has_poly:
                stats["mixed_files_fixed"] += 1
                split_stats["mixed_files_fixed"] += 1

            if file_changed:
                new_text = "\n".join(
                    f"{cls_id} {xc:.6f} {yc:.6f} {w:.6f} {h:.6f}"
                    for cls_id, xc, yc, w, h in converted_rows
                )
                lbl_path.write_text(new_text + ("\n" if new_text else ""), encoding="utf-8")
                stats["modified_files"] += 1

            if not converted_rows:
                split_stats["empty_files"] += 1

            for cls_id, *_ in converted_rows:
                cls_key = class_names[cls_id] if (class_names and cls_id < len(class_names)) else str(cls_id)
                split_stats["class_counts"][cls_key] = split_stats["class_counts"].get(cls_key, 0) + 1
                split_stats["boxes"] += 1

        stats["splits"][split] = split_stats

    return stats


def rewrite_clean_data_yaml(dataset_dir: Path) -> Path:
    """Normalize data.yaml inside dataset_dir so relative/Colab/local paths always resolve."""
    yaml_path = dataset_dir / "data.yaml"
    if not yaml_path.exists():
        raise FileNotFoundError(f"data.yaml not found in {dataset_dir}")

    raw_text = yaml_path.read_text(encoding="utf-8")
    cfg = yaml.safe_load(raw_text) or {}
    names = cfg.get("names", HYGIENE_CLASSES)
    if isinstance(names, dict):
        names = [names[k] for k in sorted(names.keys())]

    val_split = "valid/images" if (dataset_dir / "valid" / "images").is_dir() else "val/images"
    clean_cfg = {
        "path": str(dataset_dir.resolve()),
        "train": "train/images",
        "val": val_split,
    }
    if (dataset_dir / "test" / "images").is_dir():
        clean_cfg["test"] = "test/images"

    clean_cfg["nc"] = len(names)
    clean_cfg["names"] = names

    if "roboflow" in cfg:
        clean_cfg["roboflow"] = cfg["roboflow"]

    new_text = yaml.safe_dump(clean_cfg, sort_keys=False)
    if raw_text != new_text:
        yaml_path.write_text(new_text, encoding="utf-8")
    return yaml_path


def extract_and_clean_dataset(
    zip_path: str,
    output_dir: str = "datasets/kitchen_hygiene",
    overwrite: bool = False,
) -> tuple[str, dict]:
    """
    Extract a YOLO dataset zip into output_dir, fix data.yaml paths, and convert
    any polygon/mixed labels into valid 5-token detection bounding boxes.
    """
    src_zip = Path(zip_path)
    if not src_zip.exists():
        raise FileNotFoundError(f"Dataset zip not found: {src_zip}")

    dest_dir = Path(output_dir)
    if not dest_dir.is_absolute():
        dest_dir = PROJECT_ROOT / dest_dir

    yaml_file = dest_dir / "data.yaml"
    needs_extract = overwrite or not yaml_file.exists()

    if needs_extract:
        if overwrite and dest_dir.exists():
            print(f"[INFO] Removing existing directory before re-extract: {dest_dir}")
            shutil.rmtree(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        print(f"[EXTRACT] Extracting {src_zip} -> {dest_dir} ...")
        with zipfile.ZipFile(src_zip, "r") as zf:
            zf.extractall(dest_dir)
        print("[OK] Extraction complete.")
    else:
        print(f"[INFO] Dataset already extracted at {dest_dir}; running label verification/cleanup.")

    # Handle case where zip wraps everything inside a single subfolder
    if not (dest_dir / "data.yaml").exists():
        nested_yamls = list(dest_dir.glob("*/data.yaml"))
        if len(nested_yamls) == 1:
            nested_root = nested_yamls[0].parent
            for item in nested_root.iterdir():
                target = dest_dir / item.name
                if not target.exists():
                    shutil.move(str(item), str(target))
            shutil.rmtree(nested_root, ignore_errors=True)

    yaml_path = rewrite_clean_data_yaml(dest_dir)
    cfg = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    names = cfg.get("names", HYGIENE_CLASSES)

    print("[CLEAN] Auditing and converting polygon/mixed annotations to YOLO bounding boxes...")
    stats = normalize_yolo_labels(dest_dir, class_names=names)

    # Clear any stale Ultralytics *.cache files so regenerated clean labels are used
    for cache_file in dest_dir.rglob("*.cache"):
        cache_file.unlink(missing_ok=True)

    print("[OK] Label cleanup summary:")
    print(f"     Files scanned        : {stats['total_label_files']}")
    print(f"     Files normalized     : {stats['modified_files']}")
    print(f"     Mixed seg+box fixed  : {stats['mixed_files_fixed']}")
    print(f"     Polygons -> BBox     : {stats['polygons_converted']}")
    print(f"     Duplicates removed   : {stats['duplicates_removed']}")
    print(f"     Invalid rows dropped : {stats['invalid_rows_dropped']}")
    for split, sdata in stats["splits"].items():
        print(f"     [{split}] {sdata['files']} files, {sdata['boxes']} boxes -> {sdata['class_counts']}")

    return str(yaml_path), stats


def check_and_prepare_dataset(data_yaml_path: str, clean_labels: bool = True) -> dict:
    """Validate and optionally normalize a YOLO dataset's data.yaml and labels."""
    yaml_path = Path(data_yaml_path)
    if not yaml_path.exists():
        print(f"[ERROR] Dataset config not found: {data_yaml_path}")
        sys.exit(1)

    dataset_dir = yaml_path.resolve().parent
    if clean_labels:
        yaml_path = rewrite_clean_data_yaml(dataset_dir)

    with open(yaml_path, "r", encoding="utf-8") as f:
        data_cfg = yaml.safe_load(f)

    names = data_cfg.get("names", [])
    if isinstance(names, dict):
        names = [names[k] for k in sorted(names.keys())]

    print(f"[OK] Loaded dataset config: {yaml_path}")
    print(f"     Classes ({len(names)}): {names}")

    if clean_labels:
        stats = normalize_yolo_labels(dataset_dir, class_names=names)
        if stats["polygons_converted"] or stats["mixed_files_fixed"]:
            print(
                f"[CLEAN] Normalized {stats['polygons_converted']} polygon annotations "
                f"and fixed {stats['mixed_files_fixed']} mixed label files."
            )
            for cache_file in dataset_dir.rglob("*.cache"):
                cache_file.unlink(missing_ok=True)

    missing_classes = [c for c in VIOLATION_CLASSES if c not in names]
    if missing_classes:
        print(f"[WARN] Dataset is missing standard violation classes: {missing_classes}")

    return data_cfg


def download_from_roboflow(api_key: str, workspace: str, project: str, version: int, dest_dir: str = "datasets"):
    """Helper to download a YOLOv8 dataset directly from Roboflow."""
    try:
        from roboflow import Roboflow
    except ImportError:
        print("[ERROR] 'roboflow' package is not installed. Run: pip install roboflow")
        sys.exit(1)

    print(f"[INFO] Downloading dataset from Roboflow ({workspace}/{project} v{version})...")
    rf = Roboflow(api_key=api_key)
    proj = rf.workspace(workspace).project(project)
    dataset = proj.version(version).download("yolov8", location=os.path.join(dest_dir, project))
    yaml_path = os.path.join(dataset.location, "data.yaml")
    rewrite_clean_data_yaml(Path(dataset.location))
    normalize_yolo_labels(Path(dataset.location))
    print(f"[OK] Dataset downloaded and cleaned at: {yaml_path}")
    return yaml_path


def _print_validation_table(metrics, title: str = "Validation Results") -> None:
    """Pretty-print overall and per-class detection metrics from Ultralytics validator."""
    print(f"\n[METRICS] {title}")
    box = getattr(metrics, "box", None)
    if box is None:
        print("  No bounding box metrics returned.")
        return

    print(
        f"  Overall -> P: {box.mp:.4f} | R: {box.mr:.4f} | "
        f"mAP@50: {box.map50:.4f} | mAP@50-95: {box.map:.4f}"
    )

    names = getattr(metrics, "names", {}) or {}
    ap_class_index = getattr(box, "ap_class_index", [])
    if len(ap_class_index) == 0:
        return

    print("  Per-class breakdown:")
    print(f"    {'Class':<14} {'Precision':>10} {'Recall':>10} {'AP@50':>10} {'AP@50-95':>10}")
    print("    " + "-" * 58)
    for i, cls_idx in enumerate(ap_class_index):
        cls_name = names.get(int(cls_idx), str(cls_idx))
        p_i, r_i, ap50_i, ap_i = box.class_result(i)
        print(f"    {cls_name:<14} {p_i:>10.4f} {r_i:>10.4f} {ap50_i:>10.4f} {ap_i:>10.4f}")


def evaluate_model(model_path: str, data_yaml: str, split: str = "val", imgsz: int = 640, batch_size: int = 16, device: str = ""):
    """Evaluate a YOLO model checkpoint on val or test split and print per-class AP."""
    from ultralytics import YOLO

    check_and_prepare_dataset(data_yaml, clean_labels=True)
    model = YOLO(model_path)
    val_kwargs = {
        "data": data_yaml,
        "split": split,
        "imgsz": imgsz,
        "batch": batch_size,
        "verbose": False,
    }
    if device:
        val_kwargs["device"] = device

    print(f"[EVAL] Running validation on split='{split}' for {model_path} (imgsz={imgsz})...")
    metrics = model.val(**val_kwargs)
    _print_validation_table(metrics, title=f"{Path(model_path).name} ({split} split)")
    return metrics


def export_model_weights(model_path: Path, export_format: str, imgsz: int = 640) -> list[Path]:
    """Export trained .pt weights to OpenVINO and/or ONNX formats."""
    from ultralytics import YOLO

    exported: list[Path] = []
    if export_format == "none":
        return exported

    formats = ["openvino", "onnx"] if export_format == "both" else [export_format]
    yolo = YOLO(str(model_path))

    for fmt in formats:
        try:
            print(f"[EXPORT] Exporting {model_path.name} -> {fmt} (imgsz={imgsz})...")
            if fmt == "openvino":
                out_path = yolo.export(format="openvino", half=False, dynamic=False, imgsz=imgsz)
            elif fmt == "onnx":
                out_path = yolo.export(format="onnx", opset=12, simplify=True, imgsz=imgsz)
            else:
                out_path = yolo.export(format=fmt, imgsz=imgsz)
            exported.append(Path(str(out_path)))
            print(f"[OK] Exported: {out_path}")
        except Exception as exc:
            print(f"[WARN] Export to '{fmt}' failed (install optional runtime if needed): {exc}")
    return exported


def deploy_weights(best_weights_path: Path, exported_artifacts: list[Path] | None = None) -> None:
    """Safely back up existing best.pt and deploy new weights + optional OpenVINO/ONNX artifacts."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target_pt = PROJECT_ROOT / "best.pt"
    if target_pt.exists():
        backup_pt = PROJECT_ROOT / f"best.pt.backup_{timestamp}"
        shutil.copy2(target_pt, backup_pt)
        print(f"[BACKUP] Backed up existing model to: {backup_pt.name}")

    shutil.copy2(best_weights_path, target_pt)
    print(f"[DEPLOY] Deployed new best.pt -> {target_pt}")

    for artifact in exported_artifacts or []:
        if not artifact.exists():
            continue
        if artifact.is_dir():
            dest_dir = PROJECT_ROOT / "best_openvino_model"
            if dest_dir.exists():
                shutil.rmtree(dest_dir)
            shutil.copytree(artifact, dest_dir)
            print(f"[DEPLOY] Deployed OpenVINO model dir -> {dest_dir}")
        elif artifact.suffix == ".onnx":
            dest_onnx = PROJECT_ROOT / "best.onnx"
            shutil.copy2(artifact, dest_onnx)
            print(f"[DEPLOY] Deployed ONNX model -> {dest_onnx}")


def _find_latest_checkpoint() -> Path | None:
    """Return the most recently modified last.pt under runs/detect/*/weights/."""
    runs_root = PROJECT_ROOT / "runs" / "detect"
    if not runs_root.is_dir():
        return None
    candidates = sorted(
        runs_root.glob("*/weights/last.pt"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def train_model(
    data_yaml: str | None,
    base_model: str = "yolo11s.pt",
    epochs: int = 80,
    batch_size: int = 16,
    imgsz: int = 640,
    device: str = "",
    freeze_backbone: int = 0,
    patience: int = 20,
    cos_lr: bool = True,
    lr0: float = 0.01,
    copy_paste: float = 0.15,
    mixup: float = 0.10,
    close_mosaic: int = 15,
    cache: str = "",
    workers: int = 4,
    export_format: str = "none",
    auto_deploy: bool = False,
    resume_ckpt: str | None = None,
):
    """Run or resume YOLO training with tuned hyperparameters, validation metrics, and optional export/deploy."""
    import torch
    from ultralytics import YOLO

    print("=" * 65)
    print("Smart Hotel Monitoring System - YOLO Training Pipeline")
    print("=" * 65)

    cuda_ok = torch.cuda.is_available()
    print(f"[ENV] PyTorch {torch.__version__} | CUDA available: {cuda_ok}")
    if not cuda_ok and epochs > 10 and (not device or device == "cpu"):
        print(
            "[WARN] No CUDA GPU detected locally! Training 6,700+ images for 80 epochs on CPU "
            "can take 15-30+ hours. Recommended: run train_colab.ipynb on free Google Colab T4 GPU (~35 mins)."
        )

    if resume_ckpt:
        ckpt_path = _find_latest_checkpoint() if resume_ckpt == "auto" else Path(resume_ckpt)
        if ckpt_path is None or not ckpt_path.exists():
            print(f"[ERROR] No checkpoint found to resume from ({resume_ckpt}). Start a training run first.")
            sys.exit(1)

        # Read dataset path from checkpoint if --data was not overridden
        if not data_yaml:
            try:
                ckpt_blob = torch.load(str(ckpt_path), map_location="cpu", weights_only=False)
                ckpt_data = (ckpt_blob.get("train_args") or {}).get("data")
                if ckpt_data and Path(ckpt_data).exists():
                    data_yaml = str(ckpt_data)
            except Exception:
                pass
            if not data_yaml:
                default_yaml = PROJECT_ROOT / "datasets" / "kitchen_hygiene" / "data.yaml"
                if default_yaml.exists():
                    data_yaml = str(default_yaml)

        if data_yaml:
            check_and_prepare_dataset(data_yaml, clean_labels=True)

        run_name = ckpt_path.parent.parent.name
        print(f"\n[RESUME] Continuing interrupted run from: {ckpt_path}")
        model = YOLO(str(ckpt_path))
        resume_args: dict = {"resume": str(ckpt_path)}
        if data_yaml:
            resume_args["data"] = data_yaml
        if device:
            resume_args["device"] = device
        if cache:
            resume_args["cache"] = True if cache == "ram" else cache
        results = model.train(**resume_args)
    else:
        if not data_yaml:
            print("[ERROR] Please provide --data or --zip when starting a fresh training run.")
            sys.exit(1)
        check_and_prepare_dataset(data_yaml, clean_labels=True)

        run_name = f"hotel_hygiene_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        model = YOLO(base_model)

        print("\n[TRAIN] Starting training:")
        print(f"        Base model   : {base_model}")
        print(f"        Epochs       : {epochs} (patience={patience}, cos_lr={cos_lr})")
        print(f"        Batch / Size : {batch_size} / {imgsz}x{imgsz}")
        print(f"        Augmentation : mosaic=1.0 (close={close_mosaic}), copy_paste={copy_paste}, mixup={mixup}")
        print(f"        Output run   : runs/detect/{run_name}\n")

        train_args = {
            "data": data_yaml,
            "epochs": epochs,
            "batch": batch_size,
            "imgsz": imgsz,
            "project": str(PROJECT_ROOT / "runs" / "detect"),
            "name": run_name,
            "save": True,
            "pretrained": True,
            "patience": patience,
            "cos_lr": cos_lr,
            "lr0": lr0,
            "mosaic": 1.0,
            "close_mosaic": close_mosaic,
            "copy_paste": copy_paste,
            "mixup": mixup,
            "scale": 0.5,
            "fliplr": 0.5,
            "hsv_h": 0.015,
            "hsv_s": 0.5,
            "hsv_v": 0.4,
            "workers": workers,
            "verbose": True,
        }
        if device:
            train_args["device"] = device
        if freeze_backbone > 0:
            train_args["freeze"] = freeze_backbone
        if cache:
            train_args["cache"] = True if cache == "ram" else cache

        results = model.train(**train_args)

    save_dir = Path(results.save_dir)
    best_weights_path = save_dir / "weights" / "best.pt"
    if not best_weights_path.exists():
        print(f"[ERROR] Training finished but best.pt was not found at {best_weights_path}")
        sys.exit(1)

    print(f"\n[OK] Training completed! Best weights: {best_weights_path}")

    if data_yaml and Path(data_yaml).exists():
        best_model = YOLO(str(best_weights_path))
        val_metrics = best_model.val(data=data_yaml, imgsz=imgsz, split="val", verbose=False)
        _print_validation_table(val_metrics, title=f"Best Checkpoint ({run_name} - val)")

        with open(data_yaml, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        if "test" in cfg:
            test_metrics = best_model.val(data=data_yaml, imgsz=imgsz, split="test", verbose=False)
            _print_validation_table(test_metrics, title=f"Best Checkpoint ({run_name} - test)")

        summary_path = save_dir / "metrics_summary.json"
        summary_payload = {
            "base_model": base_model,
            "epochs": epochs,
            "imgsz": imgsz,
            "val_map50": float(val_metrics.box.map50),
            "val_map50_95": float(val_metrics.box.map),
            "val_precision": float(val_metrics.box.mp),
            "val_recall": float(val_metrics.box.mr),
        }
        summary_path.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")

    exported = export_model_weights(best_weights_path, export_format, imgsz=imgsz)

    if auto_deploy:
        deploy_weights(best_weights_path, exported)
        print("[OK] Model deployed cleanly. Restart the edge server to load the upgraded weights.")
    else:
        print("\n[NEXT] To deploy this model into the edge server, run:")
        print(f"       copy \"{best_weights_path}\" \"{PROJECT_ROOT / 'best.pt'}\"")


def main():
    parser = argparse.ArgumentParser(description="Clean KitchenHygiene datasets & train high-accuracy YOLO models")
    parser.add_argument("--zip", type=str, help="Path to Roboflow YOLOv8 dataset zip (e.g. D:\\KitchenHygiene.yolov8.zip)")
    parser.add_argument("--dataset-dir", type=str, default="datasets/kitchen_hygiene", help="Target directory for --zip extraction")
    parser.add_argument("--overwrite-extract", action="store_true", help="Re-extract --zip cleanly even if destination already exists")
    parser.add_argument("--prepare-only", action="store_true", help="Extract and clean dataset labels/data.yaml without starting training")
    parser.add_argument("--eval-only", action="store_true", help="Evaluate --model on --data without training")
    parser.add_argument("--split", type=str, default="val", choices=["train", "val", "test"], help="Split to evaluate in --eval-only mode")

    parser.add_argument("--data", type=str, help="Path to data.yaml (if already extracted)")
    parser.add_argument("--model", type=str, default="yolo11s.pt", help="Base weights (yolo11s.pt, yolov8s.pt, yolov8m.pt, or best.pt)")
    parser.add_argument("--epochs", type=int, default=80, help="Number of training epochs (default: 80)")
    parser.add_argument("--batch", type=int, default=16, help="Batch size (-1 for Colab auto-batch, default: 16)")
    parser.add_argument("--imgsz", type=int, default=640, help="Input image resolution (default: 640)")
    parser.add_argument("--device", type=str, default="", help="Device: '' auto, 'cpu', or '0' for GPU")
    parser.add_argument("--freeze", type=int, default=0, help="Number of backbone layers to freeze (default: 0)")
    parser.add_argument("--patience", type=int, default=20, help="Early stopping patience epochs (default: 20)")
    parser.add_argument("--no-cos-lr", action="store_true", help="Disable cosine learning rate decay")
    parser.add_argument("--lr0", type=float, default=0.01, help="Initial learning rate (default: 0.01)")
    parser.add_argument("--copy-paste", type=float, default=0.15, help="Copy-paste augmentation probability (default: 0.15)")
    parser.add_argument("--mixup", type=float, default=0.10, help="MixUp augmentation probability (default: 0.10)")
    parser.add_argument("--close-mosaic", type=int, default=15, help="Disable mosaic in last N epochs (default: 15)")
    parser.add_argument("--cache", type=str, default="", choices=["", "ram", "disk"], help="Dataset image caching mode")
    parser.add_argument("--workers", type=int, default=4, help="DataLoader worker processes (default: 4)")
    parser.add_argument("--export", type=str, default="none", choices=["none", "openvino", "onnx", "both"], help="Export format after training")
    parser.add_argument("--deploy", action="store_true", help="Automatically back up and deploy trained weights to root best.pt")
    parser.add_argument("--resume", nargs="?", const="auto", default=None, help="Resume interrupted training from latest last.pt (or specify path to last.pt)")

    # Optional Roboflow download arguments
    parser.add_argument("--roboflow-key", type=str, help="Roboflow API key to auto-download dataset")
    parser.add_argument("--rf-workspace", type=str, help="Roboflow workspace name")
    parser.add_argument("--rf-project", type=str, help="Roboflow project name")
    parser.add_argument("--rf-version", type=int, default=1, help="Roboflow dataset version (default: 1)")

    args = parser.parse_args()

    data_yaml = args.data
    if args.zip:
        data_yaml, _ = extract_and_clean_dataset(
            args.zip,
            output_dir=args.dataset_dir,
            overwrite=args.overwrite_extract,
        )
    elif args.roboflow_key and args.rf_workspace and args.rf_project:
        data_yaml = download_from_roboflow(
            args.roboflow_key, args.rf_workspace, args.rf_project, args.rf_version
        )

    if not data_yaml and not args.resume:
        print("[ERROR] Please provide --zip <dataset.zip>, --data <path/to/data.yaml>, --resume, or --roboflow-* args.")
        sys.exit(1)

    if args.prepare_only:
        check_and_prepare_dataset(data_yaml, clean_labels=True)
        print("[DONE] Dataset prepared and verified.")
        return

    if args.eval_only:
        evaluate_model(
            model_path=args.model,
            data_yaml=data_yaml,
            split=args.split,
            imgsz=args.imgsz,
            batch_size=args.batch,
            device=args.device,
        )
        return

    train_model(
        data_yaml=data_yaml,
        base_model=args.model,
        epochs=args.epochs,
        batch_size=args.batch,
        imgsz=args.imgsz,
        device=args.device,
        freeze_backbone=args.freeze,
        patience=args.patience,
        cos_lr=not args.no_cos_lr,
        lr0=args.lr0,
        copy_paste=args.copy_paste,
        mixup=args.mixup,
        close_mosaic=args.close_mosaic,
        cache=args.cache,
        workers=args.workers,
        export_format=args.export,
        auto_deploy=args.deploy,
        resume_ckpt=args.resume,
    )


if __name__ == "__main__":
    main()
