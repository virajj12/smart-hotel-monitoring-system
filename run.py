#!/usr/bin/env python3
"""
Smart Hotel Monitoring System (SHMS) - Edge Server Launcher
===========================================================
Single-command cross-platform runner for the SHMS Edge Vision Node.
Handles adaptive dependency syncing (CUDA PyTorch on NVIDIA GPUs, OpenVINO on
Intel CPUs/iGPUs), hardware detection, preflight checks, and boots FastAPI.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

# Base directories
BASE_DIR = Path(__file__).resolve().parent
os.environ.setdefault("YOLO_CONFIG_DIR", str(BASE_DIR / ".yolo"))
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
ENV_FILE = BASE_DIR / ".env"
ENV_EXAMPLE = BASE_DIR / ".env.example"
DB_FILE = BASE_DIR / "hotel_monitoring.db"
REQ_FILE = BASE_DIR / "requirements.txt"
SYNC_STATE_FILE = BASE_DIR / ".venv" / ".sync_state.json"
LEGACY_HASH_FILE = BASE_DIR / ".venv" / ".req_hash"
MODEL_PT = BASE_DIR / "best.pt"
MODEL_OV = BASE_DIR / "best_openvino_model"
MODEL_ONNX = BASE_DIR / "best.onnx"

CUDA_INDEX_CANDIDATES = (
    ("cu130", "https://download.pytorch.org/whl/cu130"),
    ("cu129", "https://download.pytorch.org/whl/cu129"),
    ("cu128", "https://download.pytorch.org/whl/cu128"),
    ("cu126", "https://download.pytorch.org/whl/cu126"),
    ("cu124", "https://download.pytorch.org/whl/cu124"),
)

# Colors for terminal output
CYAN = "\033[96m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _find_uv() -> str | None:
    uv_bin = shutil.which("uv")
    if uv_bin:
        return uv_bin
    candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python" / "Python310" / "Scripts" / "uv.exe"
    return str(candidate) if candidate.is_file() else None


def _has_nvidia_gpu() -> bool:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return False
    try:
        res = subprocess.run([smi, "-L"], capture_output=True, text=True, timeout=5)
        return res.returncode == 0 and bool(res.stdout.strip())
    except Exception:
        return False


def _probe_torch_cuda(python_exe: str | None = None) -> tuple[bool, str]:
    """Check CUDA status in a fresh subprocess so freshly installed wheels are reflected."""
    exe = python_exe or sys.executable
    try:
        res = subprocess.run(
            [exe, "-c", "import torch; print(int(torch.cuda.is_available()), torch.__version__)"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = res.stdout.strip().splitlines()[-1].split(" ", 1)
            return parts[0] == "1", (parts[1] if len(parts) > 1 else "unknown")
    except Exception:
        pass
    return False, "not installed"


def _run_pkg_install(uv_exe: str | None, args: list[str]) -> bool:
    cmd = (
        [uv_exe, "pip", "install", "--python", sys.executable, *args]
        if uv_exe
        else [sys.executable, "-m", "pip", "install", *args]
    )
    try:
        res = subprocess.run(cmd, cwd=BASE_DIR)
        return res.returncode == 0
    except Exception as exc:
        print(f"{YELLOW}[!] Package installer error: {exc}{RESET}")
        return False


def _req_sha256() -> str:
    return hashlib.sha256(REQ_FILE.read_bytes()).hexdigest() if REQ_FILE.is_file() else ""


def sync_dependencies(force: bool = False) -> None:
    """Ensure requirements and hardware-matched PyTorch (CUDA vs Intel OpenVINO) are synced."""
    curr_hash = _req_sha256()
    curr_py = f"{sys.version_info.major}.{sys.version_info.minor}"
    has_nvidia = _has_nvidia_gpu()
    cuda_ok, torch_ver = _probe_torch_cuda()

    saved_state = {}
    if SYNC_STATE_FILE.is_file():
        try:
            saved_state = json.loads(SYNC_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            saved_state = {}
    elif LEGACY_HASH_FILE.is_file():
        saved_state = {"req_hash": LEGACY_HASH_FILE.read_text(encoding="utf-8").strip()}

    hash_changed = bool(curr_hash) and curr_hash != saved_state.get("req_hash", "")
    cuda_missing_new_attempt = has_nvidia and not cuda_ok and (
        saved_state.get("py_ver") != curr_py or saved_state.get("cuda_ready") is None
    )

    if not force and not hash_changed and not cuda_missing_new_attempt:
        if has_nvidia and not cuda_ok:
            print(
                f"{YELLOW}[WARN] NVIDIA GPU detected, but PyTorch is CPU-only ({torch_ver}) on Python {curr_py}.\n"
                f"       To use your GTX/RTX GPU, run 'run.bat --install' (Python 3.11/3.12 recommended).{RESET}"
            )
        return

    if not force and hash_changed:
        print(f"{CYAN}[i] requirements.txt updated since last setup; syncing dependencies...{RESET}")

    uv_exe = _find_uv()
    extra_req_args: list[str] = []

    if has_nvidia:
        if not cuda_ok:
            print(f"{CYAN}[GPU] NVIDIA GPU detected (Python {curr_py}). Installing CUDA-enabled PyTorch...{RESET}")
            # 1) Try uv's automatic PyTorch backend resolver first if uv is available
            if uv_exe and _run_pkg_install(uv_exe, ["--torch-backend=auto", "--upgrade", "torch", "torchvision"]):
                cuda_ok, torch_ver = _probe_torch_cuda()
                if cuda_ok:
                    extra_req_args = ["--torch-backend=auto"]

            # 2) Fall back across explicit CUDA wheel indexes (handles Python 3.14 -> 3.11)
            if not cuda_ok:
                for tag, index_url in CUDA_INDEX_CANDIDATES:
                    print(f"{CYAN}[GPU] Trying PyTorch CUDA wheels ({tag})...{RESET}")
                    if _run_pkg_install(uv_exe, ["--upgrade", "torch", "torchvision", "--index-url", index_url]):
                        cuda_ok, torch_ver = _probe_torch_cuda()
                        if cuda_ok:
                            extra_req_args = ["--extra-index-url", index_url]
                            break
        else:
            print(f"{GREEN}[GPU] CUDA-enabled PyTorch is already active ({torch_ver}).{RESET}")
            # Preserve CUDA wheel index when resolving ultralytics/requirements
            cuda_tag_match = next((t for t, _ in CUDA_INDEX_CANDIDATES if t in torch_ver), "")
            if cuda_tag_match:
                extra_req_args = ["--extra-index-url", f"https://download.pytorch.org/whl/{cuda_tag_match}"]
            elif uv_exe:
                extra_req_args = ["--torch-backend=auto"]
    else:
        print(f"{YELLOW}[i] No NVIDIA GPU detected; syncing requirements (with OpenVINO on x86_64)...{RESET}")

    print(f"{YELLOW}[i] Installing/updating dependencies from requirements.txt...{RESET}")
    req_ok = _run_pkg_install(uv_exe, ["-r", "requirements.txt", *extra_req_args])

    if has_nvidia:
        cuda_ok, torch_ver = _probe_torch_cuda()
        if cuda_ok:
            print(f"{GREEN}[+] CUDA PyTorch verified active after install ({torch_ver}).{RESET}")
        else:
            print(
                f"{RED}[WARN] NVIDIA GPU detected, but CUDA PyTorch did NOT activate (got '{torch_ver}' on Python {curr_py}).\n"
                f"       Tip: On Windows, CUDA wheels are best supported on Python 3.11 / 3.12.\n"
                f"       Delete '.venv' and re-run run.bat / run.ps1 with Python 3.11 or 3.12.{RESET}"
            )

    if req_ok and curr_hash and (BASE_DIR / ".venv").is_dir():
        try:
            SYNC_STATE_FILE.write_text(
                json.dumps({"req_hash": curr_hash, "py_ver": curr_py, "cuda_ready": cuda_ok}),
                encoding="utf-8",
            )
            LEGACY_HASH_FILE.write_text(curr_hash, encoding="utf-8")
        except OSError:
            pass


def detect_hardware_summary(device_override: str = "") -> str:
    """Detect available compute hardware without mutating model weights."""
    if device_override and device_override.lower() != "auto":
        return f"Override ({device_override})"

    try:
        import torch

        if torch.cuda.is_available():
            gpu_name = torch.cuda.get_device_name(0)
            return f"NVIDIA CUDA GPU ({gpu_name})"
        mps_backend = getattr(torch.backends, "mps", None)
        if mps_backend and mps_backend.is_available():
            return "Apple Silicon MPS GPU"
    except Exception:
        pass

    if importlib.util.find_spec("openvino") is not None:
        try:
            import openvino as ov

            devs = list(ov.Core().available_devices)
            if any(d.upper().startswith("GPU") for d in devs):
                return f"Intel OpenVINO GPU ({', '.join(devs)})"
            if any(d.upper().startswith("NPU") for d in devs):
                return f"Intel OpenVINO NPU ({', '.join(devs)})"
            return f"OpenVINO CPU ({', '.join(devs)})"
        except Exception:
            pass

    return "CPU (PyTorch)"


def print_banner(host: str, port: int, central_url: str, accel_summary: str):
    """Prints a styled startup banner."""
    print(f"\n{CYAN}{BOLD}" + "=" * 70)
    print("   SMART HOTEL MONITORING SYSTEM (SHMS) - EDGE VISION NODE")
    print("=" * 70 + f"{RESET}\n")
    print(f"  {GREEN}[+] Status:{RESET}          Edge Engine Initializing...")
    print(f"  {GREEN}[+] Compute:{RESET}         {accel_summary}")
    print(f"  {GREEN}[+] Web UI:{RESET}          http://localhost:{port}")
    print(f"  {GREEN}[+] Network URL:{RESET}     http://{get_local_ip()}:{port}")
    if central_url:
        print(f"  {GREEN}[+] Central Cloud:{RESET}   {central_url}")
    else:
        print(f"  {YELLOW}[!] Central Cloud:{RESET}   Standalone Mode (CENTRAL_SERVER_URL not set)")
    print(f"  {GREEN}[+] Working Dir:{RESET}     {BASE_DIR}")
    print(f"\n{CYAN}" + "-" * 70 + f"{RESET}\n")


def get_local_ip() -> str:
    """Best-effort discovery of local LAN IP."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def preflight_checks():
    """Validates runtime prerequisites and sets up default configs."""
    if sys.version_info < (3, 10):
        print(f"{YELLOW}[!] Warning: Python 3.10+ recommended. Current: {sys.version}{RESET}")

    if not ENV_FILE.exists():
        if ENV_EXAMPLE.exists():
            print(f"{YELLOW}[i] .env not found. Auto-creating from .env.example...{RESET}")
            shutil.copy(ENV_EXAMPLE, ENV_FILE)
            print(f"{GREEN}[✓] Created .env configuration file.{RESET}")
        else:
            print(f"{YELLOW}[!] Neither .env nor .env.example found. Creating minimal .env...{RESET}")
            ENV_FILE.write_text(
                "CAMERA_ADMIN_PASSWORD=change_this_admin_pass\n"
                "NOTIFICATION_WEBHOOK_URL=\n"
                "CENTRAL_SERVER_URL=http://localhost:3000\n"
                "EDGE_NODE_ID=edge-local-01\n"
            )

    found_models = []
    if MODEL_PT.exists():
        found_models.append(MODEL_PT.name)
    if MODEL_OV.is_dir():
        found_models.append(MODEL_OV.name)
    if MODEL_ONNX.exists():
        found_models.append(MODEL_ONNX.name)

    if found_models:
        print(f"{GREEN}[✓] AI Model weights ready: {', '.join(found_models)}{RESET}")
    else:
        print(f"{YELLOW}[!] Note: No local model weights (best.pt / best_openvino_model) found in root.{RESET}")

    if not (FRONTEND_DIST / "index.html").exists():
        print(f"{YELLOW}[!] Prebuilt dashboard not found in frontend/dist/index.html.{RESET}")
        npm_bin = shutil.which("npm")
        if npm_bin:
            print(f"{CYAN}[i] Node.js/npm detected. Auto-building React dashboard...{RESET}")
            frontend_dir = BASE_DIR / "frontend"
            try:
                if not (frontend_dir / "node_modules").exists():
                    print(f"{YELLOW}[i] Running npm install in frontend/...{RESET}")
                    subprocess.run(["npm", "install"], cwd=frontend_dir, check=True, shell=True)
                print(f"{YELLOW}[i] Running npm run build in frontend/...{RESET}")
                subprocess.run(["npm", "run", "build"], cwd=frontend_dir, check=True, shell=True)
                print(f"{GREEN}[✓] Frontend compiled successfully to frontend/dist!{RESET}")
            except Exception as e:
                print(f"{RED}[✗] Failed to auto-build frontend: {e}{RESET}")
        else:
            print(f"{YELLOW}[i] Node.js/npm not found. Backend will serve diagnostic setup page.{RESET}")
    else:
        print(f"{GREEN}[✓] Prebuilt React Dashboard found at frontend/dist{RESET}")


def wait_and_open_browser(url: str, port: int, timeout: int = 15):
    """Waits for the HTTP port to open, then opens the browser."""
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                time.sleep(0.5)
                webbrowser.open(url)
                return
        except (OSError, ConnectionRefusedError):
            time.sleep(0.3)
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main():
    parser = argparse.ArgumentParser(description="SHMS Edge Vision Server Launcher")
    parser.add_argument("--host", default=os.getenv("HOST", "0.0.0.0"), help="Host to bind (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")), help="Port to bind (default: 8000)")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open the browser")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload on code change")
    parser.add_argument(
        "--device",
        default=os.getenv("SHMS_DEVICE", "auto"),
        help="Inference device override: auto, cpu, 0 (CUDA GPU), xpu (Intel iGPU), npu, or mps",
    )
    parser.add_argument("--sync-deps", action="store_true", help="Sync requirements and CUDA/OpenVINO if needed, then exit")
    parser.add_argument("--force-sync-deps", action="store_true", help="Force reinstall/sync requirements and CUDA/OpenVINO, then exit")
    args = parser.parse_args()

    if args.sync_deps or args.force_sync_deps:
        sync_dependencies(force=args.force_sync_deps)
        return

    if args.device and args.device.lower() != "auto":
        os.environ["SHMS_DEVICE"] = args.device

    preflight_checks()

    central_url = ""
    try:
        from dotenv import load_dotenv
        load_dotenv(ENV_FILE)
        central_url = os.getenv("CENTRAL_SERVER_URL", "")
    except ImportError:
        pass

    accel_summary = detect_hardware_summary(args.device)
    print_banner(args.host, args.port, central_url, accel_summary)

    dashboard_url = f"http://localhost:{args.port}"
    if not args.no_browser:
        t = threading.Thread(target=wait_and_open_browser, args=(dashboard_url, args.port), daemon=True)
        t.start()

    try:
        import uvicorn
    except ImportError:
        print(f"{RED}[✗] Error: 'uvicorn' is not installed in the active Python environment.{RESET}")
        print("    Please run: pip install -r requirements.txt")
        sys.exit(1)

    try:
        if args.reload:
            uvicorn.run(
                "main:app",
                host=args.host,
                port=args.port,
                reload=True,
                log_level="info"
            )
        else:
            from main import app
            uvicorn.run(
                app,
                host=args.host,
                port=args.port,
                log_level="info"
            )
    except KeyboardInterrupt:
        print(f"\n{CYAN}[i] SHMS Edge Server stopped cleanly.{RESET}")


if __name__ == "__main__":
    main()
