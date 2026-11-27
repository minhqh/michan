"""Run all 4 Mi-chan services locally via uv and npm from a single terminal."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "src" / "backend"
AI_DIR = ROOT / "src" / "core-ai" / "michan-ai"
HW_DIR = ROOT / "src" / "hardware"
FE_DIR = ROOT / "src" / "frontend"
LOCAL_ENV_FILE = ROOT / "scripts" / ".env.local"


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise SystemExit(f"Không tìm thấy '{name}' trong PATH.")
    return path


def venv_python(project_dir: Path) -> Path:
    if os.name == "nt":
        return project_dir / ".venv" / "Scripts" / "python.exe"
    return project_dir / ".venv" / "bin" / "python"


def load_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        raise SystemExit(
            f"Chưa có {path.relative_to(ROOT)}. Hãy chạy 'uv run scripts/setup.py' trước."
        )
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        values[key.strip()] = val
    return values


def stream_output(label: str, proc: subprocess.Popen[str]) -> None:
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            sys.stdout.write(f"[{label}] {line}")
            sys.stdout.flush()
    except ValueError:
        pass


def wait_http(url: str, timeout_s: float, proc: subprocess.Popen[str], label: str) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"[{label}] đã thoát sớm với mã {proc.returncode}.")
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    print(f"[{label}] Sẵn sàng ({url})")
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(0.5)
    raise SystemExit(f"[{label}] quá thời gian chờ sẵn sàng tại {url}.")


def spawn(label: str, cmd: list[str], cwd: Path, extra_env: dict[str, str]) -> subprocess.Popen[str]:
    env = os.environ.copy()
    env.pop("VIRTUAL_ENV", None)
    env.pop("CONDA_PREFIX", None)
    env.setdefault("UV_LINK_MODE", "copy")
    env.update(extra_env)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    print(f"[{label}] Khởi chạy: {' '.join(cmd)}")
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    threading.Thread(target=stream_output, args=(label, proc), daemon=True).start()
    return proc


def stop_process(label: str, proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    print(f"[{label}] Đang dừng (PID {proc.pid})...")
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def main() -> None:
    parser = argparse.ArgumentParser(description="Chạy đồng thời AI, Backend, Hardware và Frontend bằng uv.")
    parser.add_argument("--no-ai", action="store_true", help="Không chạy Core-AI (Voice dùng fallback)")
    parser.add_argument("--no-hw", action="store_true", help="Không chạy Hardware Gateway")
    parser.add_argument("--no-fe", action="store_true", help="Không chạy Frontend Vite")
    parser.add_argument("--real-hw", action="store_true", help="Chạy Gateway với cổng Serial thật thay vì --simulate")
    parser.add_argument("--serial-port", default=None, help="Cổng Serial thật (VD: COM3 hoặc /dev/ttyUSB0)")
    args = parser.parse_args()

    uv_bin = require_tool("uv")
    cfg = load_env_file(LOCAL_ENV_FILE)
    procs: list[tuple[str, subprocess.Popen[str]]] = []

    try:
        # 1. Core-AI
        if not args.no_ai:
            ai_py = venv_python(AI_DIR)
            if not ai_py.exists():
                raise SystemExit("Thiếu .venv cho Core-AI. Chạy 'uv run scripts/setup.py' hoặc dùng --no-ai.")
            ai_proc = spawn(
                "AI",
                [
                    uv_bin,
                    "run",
                    "--no-project",
                    "--python",
                    str(ai_py),
                    "python",
                    "-m",
                    "uvicorn",
                    "src.api.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "9000",
                ],
                cwd=AI_DIR,
                extra_env={
                    "MODEL_NAME": cfg.get("MODEL_NAME", "logistic_regression"),
                    "AI_CREDENTIAL": cfg.get("AI_CREDENTIAL", ""),
                },
            )
            procs.append(("AI", ai_proc))
            wait_http("http://127.0.0.1:9000/health", timeout_s=60, proc=ai_proc, label="AI")

        # 2. Backend
        if not venv_python(BACKEND_DIR).exists():
            raise SystemExit("Thiếu .venv cho Backend. Hãy chạy 'uv run scripts/setup.py'.")
        be_env = dict(cfg)
        if args.no_ai:
            be_env["NLP_URL"] = ""
            be_env["RECOMMEND_URL"] = ""
        be_proc = spawn(
            "BE",
            [
                uv_bin,
                "run",
                "--no-sync",
                "python",
                "-m",
                "michan_backend.gateway.runner",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
            ],
            cwd=BACKEND_DIR,
            extra_env=be_env,
        )
        procs.append(("BE", be_proc))
        wait_http("http://127.0.0.1:8000/openapi.json", timeout_s=30, proc=be_proc, label="BE")

        # 3. Hardware Gateway
        if not args.no_hw:
            if not venv_python(HW_DIR).exists():
                raise SystemExit("Thiếu .venv cho Hardware. Hãy chạy 'uv run scripts/setup.py'.")
            hw_db = cfg.get("MICHAN_GATEWAY_DB", "ledger_local.db")
            hw_db_path = Path(hw_db) if Path(hw_db).is_absolute() else (HW_DIR / hw_db)
            hw_cmd = [uv_bin, "run", "--no-sync", "python", "-m", "gateway.runner"]
            if args.real_hw:
                if args.serial_port:
                    hw_cmd.extend(["--serial-port", args.serial_port])
            else:
                hw_cmd.append("--simulate")
            hw_proc = spawn(
                "HW",
                hw_cmd,
                cwd=HW_DIR,
                extra_env={
                    "GATEWAY_ID": cfg.get("GATEWAY_ID", "gateway-01"),
                    "MICHAN_WS_URL": "ws://127.0.0.1:8000/ws/v1/gateway",
                    "GATEWAY_CREDENTIAL": cfg.get("GATEWAY_CREDENTIAL", ""),
                    "MICHAN_GATEWAY_DB": str(hw_db_path),
                },
            )
            procs.append(("HW", hw_proc))

        # 4. Frontend
        if not args.no_fe:
            npm_bin = require_tool("npm")
            fe_proc = spawn("FE", [npm_bin, "run", "dev"], cwd=FE_DIR, extra_env={})
            procs.append(("FE", fe_proc))

        print(
            "\n=== Hệ thống đã lên đủ: "
            "FE http://localhost:5173 | BE http://127.0.0.1:8000/docs | AI http://127.0.0.1:9000/health ==="
        )
        print("=== Nhấn Ctrl+C để dừng toàn bộ ===\n")

        while True:
            for label, proc in procs:
                code = proc.poll()
                if code is not None:
                    print(f"\n[{label}] đã dừng bất ngờ (exit {code}). Đang tắt các dịch vụ còn lại...")
                    return
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nNhận Ctrl+C — đang dừng toàn bộ dịch vụ...")
    finally:
        for label, proc in reversed(procs):
            stop_process(label, proc)
        print("Đã dọn sạch toàn bộ tiến trình.")


if __name__ == "__main__":
    main()