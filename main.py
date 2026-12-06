"""
Smart Hotel Monitoring System - FastAPI Application
Supports multi-camera CCTV streams (RTSP/HTTP/Webcam/File),
YOLOv8 violation detection, AMFV verification, SQLite persistence,
and real-time web dashboard.
"""

import os
import sys
import shutil
import subprocess
import importlib.util

# Isolate Ultralytics settings to local workspace to prevent Windows AppData permission issues
os.environ.setdefault("YOLO_CONFIG_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".yolo"))

from fastapi import FastAPI, Request, HTTPException, Body
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse, Response, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from ultralytics import YOLO
import cv2
import numpy as np
from datetime import datetime
import smtplib
from email.message import EmailMessage
import threading
import time
import os
import uuid

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass
import csv
import io
import json
import zipfile
import urllib.request
import urllib.parse
import mimetypes
from typing import Optional, List, Dict, Any

# Ensure proper MIME types on Windows (prevents Chrome strict MIME type error on module scripts)
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

from database import Database, mask_url_credentials, sanitize_camera_dict
from camera_manager import CameraManager, VIOLATIONS, PESTS, fp16_yolo_kwarg
from utils.alert_dispatcher import NotificationHub

app = FastAPI(title="Smart Hotel Monitoring System")

# Safe CORS configuration (Explicit origins for local Vite frontend & electron/browser)
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8000,http://127.0.0.1:8000,http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

templates = Jinja2Templates(directory="templates")

# Folder to save snapshot images for emails & dashboard
SNAPSHOT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "snapshots")
os.makedirs(SNAPSHOT_DIR, exist_ok=True)
app.mount("/snapshots", StaticFiles(directory=SNAPSHOT_DIR), name="snapshots")

# Mount dedicated React UI static build assets
FRONTEND_DIST = os.path.join(os.path.dirname(__file__), "frontend", "dist")
assets_dir = os.path.join(FRONTEND_DIST, "assets")
os.makedirs(assets_dir, exist_ok=True)
app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

def _is_export_fresh(export_path: str, pt_path: str) -> bool:
    """Return True if an exported OpenVINO/ONNX artifact exists and is not older than best.pt."""
    if not os.path.exists(export_path):
        return False
    if not os.path.isfile(pt_path):
        return True
    try:
        target_mtime = os.path.getmtime(export_path)
        if os.path.isdir(export_path):
            xml_files = [os.path.join(export_path, f) for f in os.listdir(export_path) if f.endswith(".xml")]
            if not xml_files:
                return False
            target_mtime = max(os.path.getmtime(f) for f in xml_files)
        return target_mtime >= (os.path.getmtime(pt_path) - 1.0)
    except OSError:
        return False


def _find_nvidia_smi() -> str | None:
    """Locate nvidia-smi on PATH or standard Windows NVIDIA driver locations."""
    smi = shutil.which("nvidia-smi")
    if smi:
        return smi
    if os.name == "nt":
        for candidate in (
            os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe"),
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "NVIDIA Corporation", "NVSMI", "nvidia-smi.exe"),
        ):
            if os.path.isfile(candidate):
                return candidate
    return None


def _probe_compute_hardware() -> dict:
    """Detect available GPU/iGPU/NPU compute backends across Windows, Linux, and macOS."""
    info = {
        "cuda": False,
        "cuda_nms_ok": False,
        "cuda_error": "",
        "cuda_device": "0",
        "cuda_name": "",
        "cuda_fp16": False,
        "tensorrt": importlib.util.find_spec("tensorrt") is not None,
        "mps": False,
        "ov_devices": [],
        "ov_gpu_name": "",
        "nvidia_smi": False,
        "nvidia_gpu_name": "",
        "torch_ver": "unknown",
    }
    try:
        import torch

        info["torch_ver"] = str(torch.__version__)
        cuda_avail = bool(torch.cuda.is_available())
        if cuda_avail and torch.cuda.device_count() > 0:
            # Prefer highest-VRAM discrete CUDA GPU when multiple CUDA adapters exist
            best_idx = max(
                range(torch.cuda.device_count()),
                key=lambda idx: torch.cuda.get_device_properties(idx).total_memory,
            )
            props = torch.cuda.get_device_properties(best_idx)
            info["cuda_device"] = str(best_idx)
            info["cuda_name"] = str(props.name)
            info["cuda_fp16"] = props.major >= 7  # Volta/Turing/Ampere+ (e.g. RTX 20/30/40xx)
            try:
                import torchvision

                b = torch.tensor([[0.0, 0.0, 10.0, 10.0]], device=f"cuda:{best_idx}")
                s = torch.tensor([0.9], device=f"cuda:{best_idx}")
                torchvision.ops.nms(b, s, 0.5)
                info["cuda_nms_ok"] = True
                info["cuda"] = True
                try:
                    torch.backends.cudnn.benchmark = True
                except Exception:
                    pass
            except Exception as nms_exc:
                info["cuda_nms_ok"] = False
                info["cuda_error"] = f"torchvision CUDA NMS unavailable ({nms_exc})"
                info["nvidia_smi"] = True
                info["nvidia_gpu_name"] = str(props.name)
        mps_backend = getattr(torch.backends, "mps", None)
        info["mps"] = bool(mps_backend and mps_backend.is_available())
    except Exception:
        pass

    if not info["cuda"]:
        smi = _find_nvidia_smi()
        if smi:
            try:
                res = subprocess.run([smi, "-L"], capture_output=True, text=True, timeout=3)
                if res.returncode == 0 and res.stdout.strip():
                    info["nvidia_smi"] = True
                    info["nvidia_gpu_name"] = res.stdout.strip().splitlines()[0].strip()
            except Exception:
                pass

    if importlib.util.find_spec("openvino") is not None:
        try:
            import openvino as ov

            core = ov.Core()
            devs = list(core.available_devices)
            info["ov_devices"] = devs
            gpu_dev = next((d for d in devs if d.upper().startswith("GPU")), None)
            if gpu_dev:
                try:
                    info["ov_gpu_name"] = str(core.get_property(gpu_dev, "FULL_DEVICE_NAME"))
                except Exception:
                    info["ov_gpu_name"] = "Intel Integrated GPU"
        except Exception:
            info["ov_devices"] = []
    return info


def _select_edge_model() -> tuple[YOLO, str, str, dict]:
    """
    Universally select and warm up the fastest compatible model + device:
      1. SHMS_MODEL_PATH / SHMS_DEVICE overrides (if set)
      2. NVIDIA CUDA GPU -> TensorRT best.engine (if ready) or best.pt FP16 on discrete CUDA GPU
      3. Apple Silicon GPU -> best.pt on device='mps'
      4. OpenVINO (Intel iGPU/NPU/CPU) -> best_openvino_model on 'xpu'/'npu'/'cpu'
      5. Universal fallback -> best.pt on device='cpu'
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))
    pt_file = os.path.join(base_dir, "best.pt")
    pt_ref = pt_file if os.path.isfile(pt_file) else "best.pt"
    ov_dir = os.path.join(base_dir, "best_openvino_model")
    trt_file = os.path.join(base_dir, "best.engine")

    env_model = os.environ.get("SHMS_MODEL_PATH", "").strip()
    env_device = os.environ.get("SHMS_DEVICE", "").strip()
    hw = _probe_compute_hardware()

    cuda_warning = ""
    if hw.get("nvidia_smi") and not hw["cuda"]:
        gpu_hint = hw.get("nvidia_gpu_name") or "NVIDIA GPU"
        if hw.get("cuda_error"):
            cuda_warning = (
                f"{gpu_hint} detected, but torchvision lacks CUDA support ({hw['cuda_error']}). "
                "Run 'run.bat --install' or '.\\run.ps1 --install' to reinstall paired CUDA torchvision."
            )
        else:
            cuda_warning = (
                f"{gpu_hint} detected, but PyTorch is CPU-only ({hw['torch_ver']}) on Python "
                f"{sys.version_info.major}.{sys.version_info.minor}. Run 'run.bat --install' or '.\\run.ps1 --install' to enable CUDA."
            )
        print(f"⚠️ {cuda_warning}")

    # Tuple layout: (path_str, label, target_dev, is_exported, use_half, device_label)
    candidates: list[tuple[str, str, str, bool, bool, str]] = []

    if env_model:
        t_dev = env_device or (hw["cuda_device"] if hw["cuda"] else "cpu")
        t_half = hw["cuda"] and hw["cuda_fp16"] and t_dev not in {"cpu", "xpu", "npu", "mps"}
        candidates.append((env_model, os.path.basename(env_model) or env_model, t_dev, env_model != pt_ref, t_half, f"Override ({t_dev})"))

    if hw["cuda"] and env_device != "cpu":
        cuda_dev = env_device or hw["cuda_device"]
        cuda_half = hw["cuda_fp16"] and cuda_dev not in {"cpu", "xpu", "npu", "mps"}
        cuda_tag = "CUDA FP16" if cuda_half else "CUDA FP32"
        cuda_label = f"{hw['cuda_name'] or 'NVIDIA CUDA'} ({cuda_tag})"
        if hw["tensorrt"] and _is_export_fresh(trt_file, pt_file):
            candidates.append((trt_file, "best.engine", cuda_dev, True, cuda_half, f"{hw['cuda_name'] or 'NVIDIA'} (TensorRT)"))
        candidates.append((pt_ref, "best.pt", cuda_dev, False, cuda_half, cuda_label))
    elif hw["mps"] and env_device != "cpu":
        candidates.append((pt_ref, "best.pt", env_device or "mps", False, False, "Apple Silicon MPS GPU"))

    ov_devs = hw["ov_devices"]
    has_ov_gpu = any(d.upper().startswith("GPU") for d in ov_devs)
    has_ov_npu = any(d.upper().startswith("NPU") for d in ov_devs)
    # Queue OpenVINO whenever available (either primary when CUDA absent/broken, or fallback if CUDA candidate fails)
    prefer_ov = bool(ov_devs) and env_device != "cpu"

    if prefer_ov:
        if not _is_export_fresh(ov_dir, pt_file) and os.path.isfile(pt_file):
            try:
                print("⚙️ Exporting fresh OpenVINO model from best.pt for OpenVINO acceleration...")
                YOLO(pt_file).export(format="openvino", dynamic=False, imgsz=640, **fp16_yolo_kwarg())
            except Exception as exc:
                print(f"⚠️ OpenVINO auto-export skipped ({exc}); using best.pt.")

        if _is_export_fresh(ov_dir, pt_file):
            ov_target = env_device if env_device in {"xpu", "npu", "cpu"} else ("xpu" if has_ov_gpu else ("npu" if has_ov_npu else "cpu"))
            if ov_target == "xpu":
                ov_desc = f"{hw['ov_gpu_name'] or 'Intel iGPU'} (OpenVINO xpu)"
            elif ov_target == "npu":
                ov_desc = "Intel NPU (OpenVINO npu)"
            else:
                ov_desc = "CPU (OpenVINO FP16)"
            candidates.append((ov_dir, "best_openvino_model", ov_target, True, False, ov_desc))
            if ov_target != "cpu":
                candidates.append((ov_dir, "best_openvino_model", "cpu", True, False, "CPU (OpenVINO FP16)"))

    candidates.append((pt_ref, "best.pt", env_device if env_device in {"cpu", "0", "mps"} else "cpu", False, False, "CPU (PyTorch)"))

    dummy_frame = np.zeros((640, 640, 3), dtype=np.uint8)
    for path_str, label, target_dev, is_exported, use_half, dev_label in candidates:
        try:
            loaded = YOLO(path_str, task="detect") if is_exported else YOLO(path_str)
            infer_kw = {"device": target_dev, "imgsz": 640, "verbose": False}
            if use_half:
                infer_kw.update(fp16_yolo_kwarg())
            loaded(dummy_frame, **infer_kw)
            t_w = time.perf_counter()
            loaded(dummy_frame, **infer_kw)
            ms = (time.perf_counter() - t_w) * 1000.0
            print(f"✅ YOLO model '{label}' ready on {dev_label} (device='{target_dev}', half={use_half}, warmup={ms:.1f}ms).")
            return loaded, label, target_dev, {
                "use_half": use_half,
                "device_label": dev_label,
                "cuda_warning": cuda_warning,
            }
        except Exception as exc:
            print(f"⚠️ Candidate '{label}' (device='{target_dev}', half={use_half}) unavailable ({exc}); trying fallback...")

    fallback = YOLO(pt_ref)
    fallback(dummy_frame, device="cpu", imgsz=640, verbose=False)
    return fallback, "best.pt", "cpu", {
        "use_half": False,
        "device_label": "CPU (PyTorch)",
        "cuda_warning": cuda_warning,
    }


# Database & AI Model
db = Database("hotel_monitoring.db")
model, ACTIVE_MODEL_NAME, ACTIVE_INFER_DEVICE, ACTIVE_COMPUTE_META = _select_edge_model()
ACTIVE_USE_HALF = bool(ACTIVE_COMPUTE_META.get("use_half", False))
ACTIVE_HARDWARE_LABEL = str(ACTIVE_COMPUTE_META.get("device_label", ACTIVE_INFER_DEVICE))
ACTIVE_CUDA_WARNING = str(ACTIVE_COMPUTE_META.get("cuda_warning", ""))

# System tracking
system_start_time = time.time()

# SMTP & Notification configuration (Loaded securely from environment or settings)
SENDER_EMAIL = os.getenv("SMTP_SENDER_EMAIL", "")
APP_PASSWORD = os.getenv("SMTP_APP_PASSWORD", "")
RECEIVER_EMAIL = os.getenv("SMTP_RECEIVER_EMAIL", "")


def get_notification_hub() -> NotificationHub:
    """Build a configured NotificationHub instance with current credentials."""
    sender = db.get_setting("sender_email", SENDER_EMAIL) or SENDER_EMAIL
    password = db.get_setting("app_password", APP_PASSWORD) or APP_PASSWORD
    recipient = db.get_setting("notification_email", RECEIVER_EMAIL) or RECEIVER_EMAIL
    webhook_url = db.get_setting("webhook_url", "") or ""

    return NotificationHub(
        smtp_config={
            "host": os.getenv("SMTP_HOST", "smtp.gmail.com"),
            "port": int(os.getenv("SMTP_PORT", "465")),
            "use_ssl": True,
            "sender": sender,
            "sender_name": "Smart Hotel Monitoring AI",
            "password": password,
            "recipient": recipient,
        },
        webhook_url=webhook_url,
    )


def on_violation(
    camera_id: str,
    label: str,
    timestamp: str,
    frame,
    ratio: float,
    confidence: float,
):
    """Callback fired by CameraStream when AMFV confirms a violation."""
    safe_ts = timestamp.replace(":", "-").replace(" ", "_")
    snapshot_filename = f"{camera_id}_{label}_{safe_ts}.jpg"
    snapshot_path = os.path.join("snapshots", snapshot_filename)

    # Save snapshot image (with forensic tamper-evident HUD watermark)
    try:
        from utils.watermark import save_watermarked_snapshot
        cam = camera_manager.get_camera(camera_id)
        cam_name = cam.name if cam else camera_id
        save_watermarked_snapshot(
            frame=frame,
            output_path=snapshot_path,
            metadata={
                "hotel_name": db.get_setting("hotel_name", "Grand Hotel & Suites"),
                "location": db.get_setting("edge_location", "Main Prep Kitchen"),
                "camera_name": cam_name,
                "label": label,
                "category": "pest" if label in ("cockroach", "lizard", "rat") else "hygiene",
                "confidence": confidence,
                "amfv_ratio": ratio,
                "timestamp": timestamp,
            },
        )
    except Exception as e:
        try:
            cv2.imwrite(snapshot_path, frame)
        except Exception as write_err:
            print(f"❌ Failed to save snapshot: {write_err}")

    # Persist in DB
    violation_id = None
    try:
        violation_id = db.add_violation(
            camera_id=camera_id,
            label=label,
            timestamp=timestamp,
            amfv_verified=1,
            amfv_ratio=round(ratio, 3),
            snapshot_path=snapshot_path,
            confidence=round(confidence, 3),
        )
    except Exception as e:
        print(f"❌ Failed to save violation in database: {e}")

    # Lookup camera name for notifications
    cam = camera_manager.get_camera(camera_id)
    camera_name = cam.name if cam else camera_id

    print(
        f"[{timestamp}] 🚨 [{camera_name}] AMFV Confirmed: {label} "
        f"(ratio={ratio:.2f}, conf={confidence:.2f})"
    )

    # Dispatch alerts via enterprise NotificationHub with anti-spam cooldown filter
    email_enabled = db.get_setting("email_alerts_enabled", "1") == "1"
    webhook_url = db.get_setting("webhook_url", "")

    channels = []
    if email_enabled:
        channels.append("email")
    if webhook_url:
        channels.append("webhook")

    if channels:
        try:
            hub = get_notification_hub()
            event_data = {
                "hotel_name": db.get_setting("hotel_name", "Grand Hotel & Suites"),
                "location": db.get_setting("edge_location", "Main Prep Kitchen"),
                "camera_id": camera_id,
                "camera_name": camera_name,
                "label": label,
                "category": "pest" if label in PESTS else "hygiene",
                "confidence": round(confidence, 3),
                "amfv_ratio": round(ratio, 3),
                "timestamp": timestamp,
                "incident_id": violation_id,
            }
            hub.dispatch_violation_alert(
                event_data=event_data,
                snapshot_path=snapshot_path,
                channels=channels,
            )
        except Exception as e:
            print(f"❌ Alert dispatch error: {e}")

    # Auto-sync to Central Server whenever >= 5 unsynced snapshots accumulate locally
    try:
        if "edge_sync" in globals() and edge_sync:
            edge_sync.notify_new_violation()
    except Exception:
        pass



# Initialize CameraManager with YOLO model and callback
camera_manager = CameraManager(
    model=model,
    on_violation=on_violation,
    device=ACTIVE_INFER_DEVICE,
    use_half=ACTIVE_USE_HALF,
)

# Edge-to-Central duplex synchronization manager
from edge_sync import EdgeSyncManager
edge_sync = EdgeSyncManager(db=db, camera_manager=camera_manager)


def _apply_saved_settings() -> None:
    """Load persisted calibration, AMFV, and cooldown settings onto all active streams."""
    saved_settings = db.get_all_settings()
    camera_manager.update_all_configs(
        window_size=int(saved_settings.get("amfv_window", 10)),
        threshold_pest=float(saved_settings.get("amfv_threshold_pest", 0.2)),
        threshold_hygiene=float(saved_settings.get("amfv_threshold_hygiene", 0.4)),
        cooldown=max(0, int(saved_settings.get("cooldown_seconds", 30))),
        conf_threshold=float(saved_settings.get("conf_threshold", 0.45)),
        geometric_filter=saved_settings.get("geometric_filter", "1") == "1",
        imgsz=int(saved_settings.get("imgsz", 640)),
        iou_threshold=float(saved_settings.get("iou_threshold", 0.45)),
        enable_tta=saved_settings.get("enable_tta", "0") == "1",
    )


@app.on_event("startup")
def startup_event():
    """Load enabled cameras from the database and start streaming."""
    # Start background edge synchronization with Central Fleet Server
    try:
        edge_sync.start()
        # Automatically trigger sync if >= 5 unsynced snapshots exist on startup
        edge_sync.notify_new_violation()
    except Exception as e:
        print(f"⚠️ [Edge Sync] Start warning: {e}")

    saved_cameras = db.list_cameras()
    if not saved_cameras:
        # Auto-seed a default camera so the dashboard has an active feed out of the box
        default_source = "demo1.mp4" if os.path.exists("demo1.mp4") else ("demo.mp4" if os.path.exists("demo.mp4") else "0")
        default_type = "file" if (os.path.exists("demo1.mp4") or os.path.exists("demo.mp4")) else "webcam"
        try:
            db.add_camera(
                camera_id="cam_main",
                name="Kitchen Main Camera",
                source=default_source,
                location="Kitchen - Cooking Station",
                source_type=default_type,
                enabled=1,
                mirror=1 if default_type == "webcam" else 0,
            )
            saved_cameras = db.list_cameras()
            print(f"📹 Seeded default camera: Kitchen Main Camera ({default_source})")
        except Exception as e:
            print(f"❌ Failed to seed default camera: {e}")

    for cam in saved_cameras:
        if cam.get("enabled", 1):
            try:
                cam_type = cam.get("source_type", "rtsp")
                cam_mirror = bool(cam.get("mirror", 1 if cam_type == "webcam" else 0))
                camera_manager.add_camera(
                    name=cam["name"],
                    source=cam["source"],
                    location=cam.get("location", ""),
                    source_type=cam_type,
                    camera_id=cam["id"],
                    mirror=cam_mirror,
                )
                print(f"📹 Started camera: {cam['name']} ({cam['id']})")
            except Exception as e:
                print(f"❌ Error starting camera {cam['id']}: {e}")

    # Load and apply calibration & AMFV settings from database
    try:
        _apply_saved_settings()
    except Exception as e:
        print(f"⚠️ [Startup] Calibration apply warning: {e}")


@app.on_event("shutdown")
def shutdown_event():
    """Stop all camera streams and the duplex sync channel on shutdown."""
    camera_manager.stop_all()
    try:
        edge_sync.stop()
    except Exception as e:
        print(f"[Edge Sync] Shutdown warning: {e}")


# ── Frontend Web Dashboard ──────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    """Serve dedicated React + shadcn UI dashboard."""
    react_index = os.path.join(FRONTEND_DIST, "index.html")
    if os.path.exists(react_index):
        with open(react_index, "r", encoding="utf-8") as f:
            return HTMLResponse(
                content=f.read(),
                status_code=200,
                headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"}
            )
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"}
    )


@app.get("/favicon.svg")
def get_favicon():
    """Serve React app favicon."""
    fav = os.path.join(FRONTEND_DIST, "favicon.svg")
    if os.path.exists(fav):
        return FileResponse(fav)
    raise HTTPException(status_code=404, detail="Favicon not found")


# ── Camera Management API ───────────────────────────────────────────

@app.get("/cameras")
def get_cameras():
    """List all configured cameras with their current live status."""
    db_cameras = db.list_cameras()
    result = []
    for c in db_cameras:
        cam_id = c["id"]
        live_stream = camera_manager.get_camera(cam_id)
        is_online = bool(live_stream and live_stream.connected)
        fps = live_stream.fps if live_stream else 0.0
        frame_count = live_stream.frame_count if live_stream else 0
        running = live_stream.running if live_stream else False

        # Get violation count for this camera
        vstats = db.get_violation_stats(camera_id=cam_id)
        vcount = vstats.get("total", 0)

        result.append({
            "id": cam_id,
            "name": c["name"],
            "source": mask_url_credentials(c["source"]),
            "location": c.get("location", ""),
            "source_type": c.get("source_type", "rtsp"),
            "enabled": bool(c.get("enabled", 1)),
            "mirror": live_stream.mirror if live_stream else bool(c.get("mirror", 0)),
            "status": "online" if is_online else "offline",
            "connected": is_online,
            "fps": fps,
            "frame_count": frame_count,
            "running": running,
            "violation_count": vcount,
        })
    return JSONResponse(content=result)


@app.post("/cameras")
async def add_camera(payload: Dict[str, Any] = Body(...)):
    """
    Add a new camera.
    Accepts name, location, source_type, and either source, url, device_index, or file_path.
    """
    name = payload.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Camera name is required")

    source_type = payload.get("source_type", "rtsp").lower()
    location = payload.get("location", "").strip()

    # Determine the actual source string
    if "source" in payload and payload["source"]:
        source = str(payload["source"]).strip()
    elif "url" in payload and payload["url"]:
        source = str(payload["url"]).strip()
    elif "device_index" in payload and payload["device_index"] is not None:
        source = str(payload["device_index"]).strip()
    elif "file_path" in payload and payload["file_path"]:
        source = str(payload["file_path"]).strip()
    elif source_type == "webcam":
        source = "0"
    else:
        source = ""

    if not source:
        raise HTTPException(status_code=400, detail="Camera source or URL is required")

    username = str(payload.get("username", ""))
    password = str(payload.get("password", ""))
    mirror = (source_type == "webcam") if payload.get("mirror") is None else bool(payload.get("mirror"))
    cam_id = f"cam_{uuid.uuid4().hex[:8]}"

    # Save to database
    db_cam = db.add_camera(
        camera_id=cam_id,
        name=name,
        source=source,
        location=location,
        source_type=source_type,
        enabled=1,
        username=username,
        password=password,
        mirror=int(mirror),
    )

    # Start stream in CameraManager
    stream = camera_manager.add_camera(
        name=name,
        source=source,
        location=location,
        source_type=source_type,
        camera_id=cam_id,
        mirror=mirror,
    )
    try:
        _apply_saved_settings()
    except Exception:
        pass

    return JSONResponse(content={
        "id": cam_id,
        "name": name,
        "source": mask_url_credentials(source),
        "location": location,
        "source_type": source_type,
        "enabled": True,
        "mirror": mirror,
        "status": "online" if (stream and stream.connected) else "offline",
        "connected": bool(stream and stream.connected),
        "fps": stream.fps if stream else 0.0,
        "frame_count": stream.frame_count if stream else 0,
        "running": stream.running if stream else False,
        "violation_count": 0,
    })


@app.get("/cameras/{camera_id}")
def get_camera(camera_id: str):
    """Retrieve details for a single camera."""
    c = db.get_camera(camera_id)
    if not c:
        raise HTTPException(status_code=404, detail="Camera not found")

    live_stream = camera_manager.get_camera(camera_id)
    is_online = bool(live_stream and live_stream.connected)
    vstats = db.get_violation_stats(camera_id=camera_id)

    return JSONResponse(content={
        "id": c["id"],
        "name": c["name"],
        "source": mask_url_credentials(c["source"]),
        "location": c.get("location", ""),
        "source_type": c.get("source_type", "rtsp"),
        "enabled": bool(c.get("enabled", 1)),
        "mirror": live_stream.mirror if live_stream else bool(c.get("mirror", 0)),
        "status": "online" if is_online else "offline",
        "connected": is_online,
        "fps": live_stream.fps if live_stream else 0.0,
        "frame_count": live_stream.frame_count if live_stream else 0,
        "running": live_stream.running if live_stream else False,
        "violation_count": vstats.get("total", 0),
    })


@app.put("/cameras/{camera_id}")
async def update_camera(camera_id: str, payload: Dict[str, Any] = Body(...)):
    """Update camera configuration."""
    existing = db.get_camera(camera_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Camera not found")

    # Update fields in DB
    updated = db.update_camera(camera_id, **payload)

    # If source or source_type changed, restart the stream
    source_changed = "source" in payload and payload["source"] != existing["source"]
    type_changed = "source_type" in payload and payload["source_type"] != existing["source_type"]

    if source_changed or type_changed:
        camera_manager.remove_camera(camera_id)
        if updated.get("enabled", 1):
            camera_manager.add_camera(
                name=updated["name"],
                source=updated["source"],
                location=updated.get("location", ""),
                source_type=updated.get("source_type", "rtsp"),
                camera_id=camera_id,
                mirror=bool(updated.get("mirror", 0)),
            )
    elif "mirror" in payload and payload["mirror"] is not None:
        live_stream = camera_manager.get_camera(camera_id)
        if live_stream:
            live_stream.mirror = bool(updated.get("mirror", 0))

    return JSONResponse(content={"status": "updated", "camera": sanitize_camera_dict(updated)})


@app.delete("/cameras/{camera_id}")
def delete_camera(camera_id: str):
    """Remove a camera from the system."""
    camera_manager.remove_camera(camera_id)
    success = db.delete_camera(camera_id)
    if not success:
        raise HTTPException(status_code=404, detail="Camera not found")
    return JSONResponse(content={"status": "deleted", "id": camera_id})


@app.post("/cameras/{camera_id}/toggle")
def toggle_camera(camera_id: str):
    """Toggle a camera stream on or off."""
    c = db.get_camera(camera_id)
    if not c:
        raise HTTPException(status_code=404, detail="Camera not found")

    current_enabled = bool(c.get("enabled", 1))
    new_enabled = not current_enabled
    db.update_camera(camera_id, enabled=int(new_enabled))

    if new_enabled:
        camera_manager.add_camera(
            name=c["name"],
            source=c["source"],
            location=c.get("location", ""),
            source_type=c.get("source_type", "rtsp"),
            camera_id=camera_id,
            mirror=bool(c.get("mirror", 0)),
        )
    else:
        camera_manager.remove_camera(camera_id)

    return JSONResponse(content={"id": camera_id, "enabled": new_enabled})


@app.post("/cameras/test")
async def test_camera_connection(payload: Dict[str, Any] = Body(...)):
    """Test a camera stream connection and retrieve a snapshot preview."""
    source_type = payload.get("source_type", "rtsp").lower()

    if "source" in payload and payload["source"]:
        source = str(payload["source"]).strip()
    elif "url" in payload and payload["url"]:
        source = str(payload["url"]).strip()
    elif "device_index" in payload and payload["device_index"] is not None:
        source = str(payload["device_index"]).strip()
    elif "file_path" in payload and payload["file_path"]:
        source = str(payload["file_path"]).strip()
    elif source_type == "webcam":
        source = "0"
    else:
        source = ""

    if not source:
        return JSONResponse(content={
            "success": False,
            "error": "No source or URL provided for testing",
            "resolution": None,
            "preview": None,
        })

    result = CameraManager.test_connection(source, source_type, mirror=payload.get("mirror"))
    return JSONResponse(content=result)


# ── Live Video Streaming Feeds ──────────────────────────────────────

@app.get("/video_feed/{camera_id}")
def video_feed_camera(camera_id: str):
    """MJPEG stream for a specific camera."""
    stream = camera_manager.get_camera(camera_id)
    if not stream:
        raise HTTPException(status_code=404, detail="Camera stream not found")
    return StreamingResponse(
        stream.generate_mjpeg(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/video_feed")
def video_feed_default():
    """Default video feed (first active camera) for backwards compatibility."""
    all_cams = list(camera_manager.cameras.values())
    if not all_cams:
        raise HTTPException(status_code=404, detail="No active cameras available")
    return StreamingResponse(
        all_cams[0].generate_mjpeg(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


# ── Logs & Violations API ────────────────────────────────────────────

@app.get("/logs")
def get_logs(
    camera_id: Optional[str] = None,
    label: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
):
    """
    Get violation logs with optional camera or label filtering.
    Returns objects structured for the dashboard renderer.
    """
    raw_logs = db.get_violations(camera_id=camera_id, label=label, limit=limit, offset=offset)

    # Build camera lookup cache
    cam_names = {c["id"]: c["name"] for c in db.list_cameras()}

    formatted = []
    for r in raw_logs:
        c_id = r.get("camera_id", "")
        c_name = cam_names.get(c_id, c_id)
        snap_path = r.get("snapshot_path", "")
        snap_file = os.path.basename(snap_path) if snap_path else ""

        formatted.append({
            "id": r["id"],
            "class": r["label"],
            "label": r["label"],
            "timestamp": r["timestamp"],
            "camera_id": c_id,
            "camera_name": c_name,
            "amfv_verified": bool(r.get("amfv_verified", 0)),
            "amfv_ratio": r.get("amfv_ratio", 0.0),
            "confidence": r.get("confidence", 0.0),
            "snapshot": snap_file,
            "snapshot_path": snap_path,
            "acknowledged": bool(r.get("acknowledged", 0)),
        })

    return JSONResponse(content=formatted)


@app.delete("/clear_logs")
def clear_logs(camera_id: Optional[str] = None):
    """Clear logs and reset AMFV state."""
    deleted_count = db.clear_violations(camera_id=camera_id)

    if camera_id:
        stream = camera_manager.get_camera(camera_id)
        if stream:
            stream.reset_amfv()
    else:
        for stream in camera_manager.cameras.values():
            stream.reset_amfv()

    return JSONResponse(content={
        "status": "cleared",
        "deleted_count": deleted_count,
        "camera_id": camera_id,
    })


@app.post("/violations/{violation_id}/acknowledge")
def acknowledge_violation(violation_id: int):
    """Mark a violation as acknowledged by staff."""
    success = db.acknowledge_violation(violation_id)
    if not success:
        raise HTTPException(status_code=404, detail="Violation not found")
    return JSONResponse(content={"status": "acknowledged", "id": violation_id})


# ── Statistics & AMFV Verification Status ────────────────────────────

@app.get("/stats")
def get_stats(camera_id: Optional[str] = None):
    """Aggregate statistics for all cameras or a specific camera."""
    raw = db.get_violation_stats(camera_id=camera_id)
    total = raw.get("total", 0)
    pest = raw.get("pest", 0)
    hygiene = raw.get("hygiene", 0)
    breakdown = raw.get("breakdown", {})

    # Ensure all violations exist in breakdown dictionary
    full_breakdown = {v: breakdown.get(v, 0) for v in VIOLATIONS}

    return JSONResponse(content={
        "total": total,
        "total_violations": total,
        "pest": pest,
        "pest_detections": pest,
        "hygiene": hygiene,
        "hygiene_issues": hygiene,
        "breakdown": full_breakdown,
        "camera_id": camera_id,
    })


@app.get("/amfv_status")
def get_amfv_status(camera_id: Optional[str] = None):
    """
    Current AMFV rolling-window confirmation ratios.
    Compatible with both per-class dictionary access and legacy ratios format.
    """
    if camera_id:
        stream = camera_manager.get_camera(camera_id)
        if stream:
            amfv_data = stream.get_amfv_status()
            ratios = amfv_data["ratios"]
            confirmed_set = set(amfv_data["confirmed"])
            thresholds = amfv_data["thresholds"]
        else:
            ratios = {v: 0.0 for v in VIOLATIONS}
            confirmed_set = set()
            thresholds = {v: 0.4 for v in VIOLATIONS}
    else:
        # Aggregate across all online cameras (take maximum ratio and union of confirmed)
        ratios = {v: 0.0 for v in VIOLATIONS}
        confirmed_set = set()
        thresholds = {
            "cockroach": 0.2, "lizard": 0.2, "rat": 0.2,
            "no_apron": 0.4, "no_gloves": 0.4, "no_hairnet": 0.4,
        }

        for stream in camera_manager.cameras.values():
            if stream.connected:
                s_amfv = stream.get_amfv_status()
                for v in VIOLATIONS:
                    ratios[v] = max(ratios[v], s_amfv["ratios"].get(v, 0.0))
                confirmed_set.update(s_amfv["confirmed"])

    response_data = {
        v: {
            "ratio": round(ratios.get(v, 0.0), 3),
            "threshold": thresholds.get(v, 0.4),
            "confirmed": v in confirmed_set,
        }
        for v in VIOLATIONS
    }
    response_data["ratios"] = ratios
    response_data["confirmed"] = list(confirmed_set)
    response_data["thresholds"] = thresholds
    response_data["window_size"] = int(db.get_setting("amfv_window", 10))

    return JSONResponse(content=response_data)


@app.get("/system_info")
def get_system_info():
    """System health, uptime, and camera statistics."""
    uptime = time.time() - system_start_time
    total_cams = len(db.list_cameras())
    online_cams = sum(1 for s in camera_manager.cameras.values() if s.connected)
    total_frames = sum(s.frame_count for s in camera_manager.cameras.values())

    return JSONResponse(content={
        "model": ACTIVE_MODEL_NAME,
        "device": ACTIVE_INFER_DEVICE,
        "device_label": ACTIVE_HARDWARE_LABEL,
        "half_precision": ACTIVE_USE_HALF,
        "cuda_warning": ACTIVE_CUDA_WARNING,
        "uptime_seconds": round(uptime, 1),
        "total_cameras": total_cams,
        "online_cameras": online_cams,
        "total_frames_processed": total_frames,
        "violations_monitored": VIOLATIONS,
    })


# ── CSV, ZIP Bundle & PDF Export ──────────────────────────────────────


def _resolve_local_snapshot_file(snapshot_path: str | None) -> str | None:
    """Resolve an existing snapshot image path on disk."""
    if not snapshot_path:
        return None
    if os.path.isfile(snapshot_path):
        return snapshot_path
    fname = os.path.basename(snapshot_path)
    candidate = os.path.join(SNAPSHOT_DIR, fname)
    return candidate if os.path.isfile(candidate) else None


def _build_export_payload(request: Request, camera_id: Optional[str] = None, include_local_bundle_col: bool = False):
    """Gather violations and build UTF-8 BOM CSV text with public Snapshot URLs."""
    violations = db.get_violations(camera_id=camera_id, limit=5000)
    cam_map = {c["id"]: c["name"] for c in db.list_cameras()}
    base_url = str(request.base_url).rstrip("/")

    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output)
    headers = [
        "Violation ID", "Camera ID", "Camera Name", "Violation Type",
        "Category", "Timestamp", "AMFV Verified", "AMFV Ratio",
        "Confidence Score", "Snapshot Path", "Snapshot URL",
    ]
    if include_local_bundle_col:
        headers.append("Bundled Image File")
    headers.append("Staff Acknowledged")
    writer.writerow(headers)

    enriched = []
    for v in violations:
        c_id = v.get("camera_id", "")
        c_name = cam_map.get(c_id, c_id)
        label = v.get("label", "")
        cat = "Pest" if label in PESTS else "Hygiene"
        snap_path = v.get("snapshot_path") or ""
        snap_name = os.path.basename(snap_path) if snap_path else ""
        resolved_file = _resolve_local_snapshot_file(snap_path)
        snap_url = f"{base_url}/snapshots/{snap_name}" if snap_name else ""
        bundle_rel = f"snapshots/{snap_name}" if resolved_file else ""

        row = [
            v.get("id"),
            c_id,
            c_name,
            label,
            cat,
            v.get("timestamp"),
            "Yes" if v.get("amfv_verified") else "No",
            v.get("amfv_ratio"),
            v.get("confidence"),
            snap_path,
            snap_url,
        ]
        if include_local_bundle_col:
            row.append(bundle_rel)
        row.append("Yes" if v.get("acknowledged") else "No")
        writer.writerow(row)

        enriched.append({
            **v,
            "camera_name": c_name,
            "category_nice": cat,
            "snapshot_filename": snap_name,
            "snapshot_url": snap_url,
            "resolved_file": resolved_file,
        })

    return enriched, output.getvalue()


@app.get("/export/csv")
def export_violations_csv(request: Request, camera_id: Optional[str] = None):
    """Export violation history as a downloadable CSV spreadsheet with Snapshot URLs."""
    _, csv_text = _build_export_payload(request, camera_id=camera_id, include_local_bundle_col=False)
    filename = f"hotel_violations_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.get("/export/bundle")
def export_violations_bundle(request: Request, camera_id: Optional[str] = None):
    """Export a ZIP archive containing violations_audit.csv plus all local snapshot JPEGs."""
    enriched, csv_text = _build_export_payload(request, camera_id=camera_id, include_local_bundle_col=True)
    buf = io.BytesIO()
    added_files = set()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("violations_audit.csv", csv_text.encode("utf-8"))
        for item in enriched:
            fpath = item.get("resolved_file")
            fname = item.get("snapshot_filename")
            if fpath and fname and fname not in added_files:
                zf.write(fpath, arcname=f"snapshots/{fname}")
                added_files.add(fname)

    buf.seek(0)
    filename = f"hotel_evidence_bundle_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.get("/export/pdf")
def export_violations_pdf(request: Request, camera_id: Optional[str] = None):
    """Export a multi-page PDF hygiene & pest audit report with embedded snapshot evidence."""
    from PIL import Image, ImageDraw, ImageFont

    enriched, _ = _build_export_payload(request, camera_id=camera_id, include_local_bundle_col=False)
    hotel_name = db.get_setting("hotel_name", "Smart Hotel Kitchen") or "Smart Hotel Kitchen"
    total_cnt = len(enriched)
    pest_cnt = sum(1 for v in enriched if v["category_nice"] == "Pest")
    hyg_cnt = total_cnt - pest_cnt
    ack_cnt = sum(1 for v in enriched if v.get("acknowledged"))

    page_w, page_h = 1240, 1754
    font_cache: dict[tuple[int, bool], ImageFont.ImageFont] = {}

    def _font(size: int, bold: bool = False):
        key = (size, bold)
        if key not in font_cache:
            candidates = (
                ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
                if bold
                else ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
            )
            loaded = None
            for fp in candidates:
                if os.path.isfile(fp):
                    try:
                        loaded = ImageFont.truetype(fp, size=size)
                        break
                    except Exception:
                        pass
            font_cache[key] = loaded or ImageFont.load_default()
        return font_cache[key]

    pages: list[Image.Image] = []

    def _new_page(subtitle: str):
        pg = Image.new("RGB", (page_w, page_h), (255, 255, 255))
        dr = ImageDraw.Draw(pg)
        dr.rectangle([0, 0, page_w, 128], fill=(15, 23, 42))
        dr.text((52, 26), "SMART HOTEL MONITORING SYSTEM - AUDIT REPORT", fill=(255, 255, 255), font=_font(28, True))
        dr.text((52, 74), f"{hotel_name}  |  {subtitle}  |  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", fill=(148, 163, 184), font=_font(18, False))
        pages.append(pg)
        return pg, dr

    pg1, dr1 = _new_page("Executive Compliance Summary")
    kpis = [
        ("TOTAL INCIDENTS", str(total_cnt), (15, 23, 42)),
        ("PEST INCURSIONS", str(pest_cnt), (220, 38, 38)),
        ("HYGIENE BREACHES", str(hyg_cnt), (217, 119, 6)),
        ("REVIEWED", f"{ack_cnt} / {total_cnt}", (5, 150, 105)),
    ]
    box_w = 264
    gap = 24
    for idx, (label, val, accent) in enumerate(kpis):
        x0 = 52 + idx * (box_w + gap)
        y0 = 160
        dr1.rounded_rectangle([x0, y0, x0 + box_w, y0 + 104], radius=10, fill=(248, 250, 252), outline=(226, 232, 240), width=2)
        dr1.text((x0 + 18, y0 + 18), label, fill=(100, 116, 139), font=_font(15, True))
        dr1.text((x0 + 18, y0 + 48), val, fill=accent, font=_font(32, True))

    dr1.text((52, 298), "Recent Confirmed Incidents", fill=(15, 23, 42), font=_font(22, True))
    table_y = 340
    dr1.rectangle([52, table_y, page_w - 52, table_y + 40], fill=(241, 245, 249))
    cols = [("ID", 64), ("Timestamp", 130), ("Camera", 330), ("Violation", 520), ("Cat", 700), ("Conf", 805), ("Snapshot URL / File", 895)]
    for cname, cx in cols:
        dr1.text((cx, table_y + 10), cname, fill=(51, 65, 85), font=_font(16, True))

    y = table_y + 46
    for v in enriched[:24]:
        if y > page_h - 90:
            break
        dr1.line([(52, y + 38), (page_w - 52, y + 38)], fill=(226, 232, 240), width=1)
        row_vals = [
            (str(v.get("id", "")), 64),
            (str(v.get("timestamp", ""))[:19], 130),
            (str(v.get("camera_name", ""))[:16], 330),
            (str(v.get("label", "")).replace("_", " ").upper()[:15], 520),
            (v["category_nice"], 700),
            (f"{round(float(v.get('confidence') or 0) * 100)}%", 805),
            ((v.get("snapshot_filename") or "N/A")[:34], 895),
        ]
        for text_val, cx in row_vals:
            dr1.text((cx, y + 8), text_val, fill=(30, 41, 59), font=_font(15, False))
        y += 42

    # Photographic evidence pages (up to 24 snapshots, 6 per page)
    with_images = [v for v in enriched if v.get("resolved_file")][:24]
    for offset in range(0, len(with_images), 6):
        chunk = with_images[offset:offset + 6]
        pg_e, dr_e = _new_page(f"Photographic Evidence ({offset + 1}-{offset + len(chunk)})")
        card_w, card_h = 550, 455
        for i, item in enumerate(chunk):
            col = i % 2
            row_idx = i // 2
            cx = 52 + col * (card_w + 36)
            cy = 162 + row_idx * (card_h + 26)
            dr_e.rounded_rectangle([cx, cy, cx + card_w, cy + card_h], radius=10, fill=(248, 250, 252), outline=(203, 213, 225), width=2)
            try:
                with Image.open(item["resolved_file"]) as im:
                    thumb = im.convert("RGB")
                    thumb.thumbnail((card_w - 24, 320))
                    tx = cx + (card_w - thumb.width) // 2
                    ty = cy + 12
                    pg_e.paste(thumb, (tx, ty))
            except Exception:
                dr_e.text((cx + 24, cy + 140), "Image unreadable", fill=(220, 38, 38), font=_font(18, False))

            cap_y = cy + 344
            title = f"#{item.get('id')} {str(item.get('label', '')).replace('_', ' ').upper()} ({round(float(item.get('confidence') or 0) * 100)}%)"
            dr_e.text((cx + 16, cap_y), title[:44], fill=(15, 23, 42), font=_font(18, True))
            dr_e.text((cx + 16, cap_y + 28), f"{item.get('camera_name')} | {item.get('timestamp')}", fill=(71, 85, 105), font=_font(15, False))
            dr_e.text((cx + 16, cap_y + 54), (item.get("snapshot_url") or "")[:58], fill=(37, 99, 235), font=_font(13, False))

    pdf_buf = io.BytesIO()
    pages[0].save(pdf_buf, format="PDF", save_all=True, append_images=pages[1:], resolution=150.0)
    pdf_buf.seek(0)
    filename = f"hotel_audit_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    return Response(
        content=pdf_buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ── Time-Series Analytics API ────────────────────────────────────────

@app.get("/analytics")
def get_analytics(camera_id: Optional[str] = None):
    """Detailed time-series and categorical violation analytics."""
    data = db.get_analytics(camera_id=camera_id)
    return JSONResponse(content=data)


# ── Evidence Snapshot Gallery API ───────────────────────────────────

@app.get("/snapshots_list")
def get_snapshots_list(camera_id: Optional[str] = None, label: Optional[str] = None, limit: int = 60):
    """Retrieve captured snapshots for the evidence gallery."""
    violations = db.get_violations(camera_id=camera_id, label=label, limit=limit)
    cam_map = {c["id"]: c["name"] for c in db.list_cameras()}

    items = []
    for v in violations:
        path = v.get("snapshot_path", "")
        fname = os.path.basename(path) if path else ""
        resolved_path = None
        if path and os.path.exists(path):
            resolved_path = path
        elif fname and os.path.exists(os.path.join("snapshots", fname)):
            resolved_path = os.path.join("snapshots", fname)

        if resolved_path:
            c_id = v.get("camera_id", "")
            filename = os.path.basename(resolved_path)
            items.append({
                "id": v["id"],
                "filename": filename,
                "url": f"/snapshots/{filename}",
                "snapshot": f"/snapshots/{filename}",
                "snapshot_path": f"/snapshots/{filename}",
                "label": v["label"],
                "category": "pest" if v["label"] in PESTS else "hygiene",
                "camera_name": cam_map.get(c_id, c_id),
                "timestamp": v["timestamp"],
                "confidence": v.get("confidence", 0.0),
                "acknowledged": bool(v.get("acknowledged", 0)),
            })
    return JSONResponse(content=items)


# ── Central Fleet Connection API ─────────────────────────────────────

@app.post("/api/central/connect")
def connect_central(payload: Dict[str, Any] = Body(...)):
    """Register this edge with the central server and open the duplex channel."""
    try:
        result = edge_sync.connect_to_central(
            central_url=str(payload.get("central_url", "")),
            hotel_name=str(payload.get("hotel_name", "")),
            kitchen_name=str(payload.get("kitchen_name", "")),
            location=str(payload.get("location", "")),
            owner_id=str(payload.get("owner_id") or ""),
            pairing_code=str(payload.get("pairing_code") or ""),
        )
        return JSONResponse(content=result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/api/central/status")
def central_status():
    """Return duplex connection state and local sync-ledger counters."""
    return JSONResponse(content=edge_sync.get_status())


@app.post("/api/central/sync_now")
def central_sync_now():
    """Run one immediate batch sync to the central server."""
    return JSONResponse(content=edge_sync.sync_now())


# ── Dynamic System Settings API ──────────────────────────────────────

@app.get("/settings")
def get_settings():
    """Retrieve current system configuration."""
    saved = db.get_all_settings()
    return JSONResponse(content={
        "conf_threshold": float(saved.get("conf_threshold", 0.45)),
        "imgsz": int(saved.get("imgsz", 640)),
        "geometric_filter": saved.get("geometric_filter", "1") == "1",
        "enable_tta": saved.get("enable_tta", "0") == "1",
        "iou_threshold": float(saved.get("iou_threshold", 0.45)),
        "amfv_window": int(saved.get("amfv_window", 10)),
        "amfv_threshold_pest": float(saved.get("amfv_threshold_pest", 0.2)),
        "amfv_threshold_hygiene": float(saved.get("amfv_threshold_hygiene", 0.4)),
        "cooldown_seconds": int(saved.get("cooldown_seconds", 30)),
        "notification_email": saved.get("notification_email", RECEIVER_EMAIL),
        "webhook_url": saved.get("webhook_url", ""),
        "email_alerts_enabled": saved.get("email_alerts_enabled", "1") == "1",
    })


@app.post("/settings")
async def update_settings(payload: Dict[str, Any] = Body(...)):
    """Update system settings and propagate to active streams."""
    conf_val = None
    if "conf_threshold" in payload and payload["conf_threshold"] is not None:
        try:
            conf_val = float(payload["conf_threshold"])
            db.set_setting("conf_threshold", str(conf_val))
        except (ValueError, TypeError):
            pass

    imgsz_val = None
    if "imgsz" in payload and payload["imgsz"] is not None:
        try:
            imgsz_val = int(payload["imgsz"])
            db.set_setting("imgsz", str(imgsz_val))
        except (ValueError, TypeError):
            pass

    geom_val = None
    if "geometric_filter" in payload:
        geom_val = bool(payload["geometric_filter"])
        db.set_setting("geometric_filter", "1" if geom_val else "0")

    tta_val = None
    if "enable_tta" in payload:
        tta_val = bool(payload["enable_tta"])
        db.set_setting("enable_tta", "1" if tta_val else "0")

    iou_val = None
    if "iou_threshold" in payload and payload["iou_threshold"] is not None:
        try:
            iou_val = float(payload["iou_threshold"])
            db.set_setting("iou_threshold", str(iou_val))
        except (ValueError, TypeError):
            pass

    window_val = None
    if "amfv_window" in payload and payload["amfv_window"] is not None:
        try:
            window_val = int(payload["amfv_window"])
            db.set_setting("amfv_window", str(window_val))
        except (ValueError, TypeError):
            pass

    pest_thresh_val = None
    if "amfv_threshold_pest" in payload and payload["amfv_threshold_pest"] is not None:
        try:
            pest_thresh_val = float(payload["amfv_threshold_pest"])
            db.set_setting("amfv_threshold_pest", str(pest_thresh_val))
        except (ValueError, TypeError):
            pass

    hygiene_thresh_val = None
    if "amfv_threshold_hygiene" in payload and payload["amfv_threshold_hygiene"] is not None:
        try:
            hygiene_thresh_val = float(payload["amfv_threshold_hygiene"])
            db.set_setting("amfv_threshold_hygiene", str(hygiene_thresh_val))
        except (ValueError, TypeError):
            pass

    cooldown_val = None
    raw_cd = payload.get("cooldown_seconds", payload.get("cooldown"))
    if raw_cd is not None:
        try:
            cooldown_val = max(0, min(3600, int(raw_cd)))
            db.set_setting("cooldown_seconds", str(cooldown_val))
        except (ValueError, TypeError):
            pass

    if "notification_email" in payload and payload["notification_email"] is not None:
        db.set_setting("notification_email", str(payload["notification_email"]).strip())

    if "webhook_url" in payload and payload["webhook_url"] is not None:
        raw_url = str(payload["webhook_url"]).strip()
        if raw_url and not raw_url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Webhook URL must use http or https")
        db.set_setting("webhook_url", raw_url)

    if "email_alerts_enabled" in payload:
        db.set_setting("email_alerts_enabled", "1" if payload["email_alerts_enabled"] else "0")

    # Propagate to running camera streams
    camera_manager.update_all_configs(
        window_size=window_val,
        threshold_pest=pest_thresh_val,
        threshold_hygiene=hygiene_thresh_val,
        cooldown=cooldown_val,
        conf_threshold=conf_val,
        geometric_filter=geom_val,
        imgsz=imgsz_val,
        iou_threshold=iou_val,
        enable_tta=tta_val,
    )

    return JSONResponse(content={"status": "saved", "message": "Settings updated successfully."})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
