"""Launch the dedicated SiteSense Super Admin Dashboard (port 5174) and ensure the FastAPI backend (port 8000) is running."""

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
SUPER_ADMIN_PORT = 5174


def _resolve_backend_python() -> str:
    """Prefer the workspace virtualenv Python when running outside an activated venv."""
    candidates = (
        ROOT_DIR / ".venv" / "Scripts" / "python.exe",
        ROOT_DIR / ".venv" / "bin" / "python",
        ROOT_DIR / "venv" / "Scripts" / "python.exe",
        ROOT_DIR / "venv" / "bin" / "python",
    )
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return sys.executable


def _is_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _is_backend_healthy() -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/api/v1/health", timeout=5.0) as resp:
            return 200 <= resp.status < 500
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def _wait_for_backend(proc: subprocess.Popen, timeout_s: float = 60.0) -> bool:
    """Wait until FastAPI responds on /api/v1/health or process exits."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        if _is_backend_healthy():
            return True
        time.sleep(0.3)
    return False


def _wait_for_port(
    host: str, port: int, proc: subprocess.Popen | None = None, timeout_s: float = 45.0
) -> bool:
    """Wait until TCP port accepts connections or optional process exits."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        if _is_port_open(host, port):
            return True
        time.sleep(0.25)
    return False


def _hl_url(url: str) -> str:
    return f"\x1b[1;4;96m{url}\x1b[0m"


def main() -> int:
    if os.name == "nt":
        os.system("")
    npm_exe = "npm.cmd" if os.name == "nt" else "npm"
    backend_python = _resolve_backend_python()

    backend_proc: subprocess.Popen | None = None
    owns_backend = False

    if _is_backend_healthy() or _is_port_open("127.0.0.1", 8000):
        print(f"Detected SiteSense Backend already running on {_hl_url('http://localhost:8000')} (reusing existing server).")
    else:
        print(f"Starting SiteSense Backend ({_hl_url('http://localhost:8000')}) with {backend_python}...")
        backend_env = os.environ.copy()
        backend_env["SITESENSE_COLOR_LOGS"] = "1"
        backend_env["PYTHONUNBUFFERED"] = "1"
        backend_env["TQDM_DISABLE"] = "1"
        backend_env["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
        backend_env["TRANSFORMERS_VERBOSITY"] = "error"
        backend_proc = subprocess.Popen([backend_python, "run.py"], cwd=str(BACKEND_DIR), env=backend_env)
        owns_backend = True
        ready = _wait_for_backend(backend_proc, timeout_s=60.0)
        if backend_proc.poll() is not None:
            print(f"Backend exited with code {backend_proc.returncode} during startup.")
            return backend_proc.returncode or 1
        if not ready:
            print("Error: Backend failed to respond at http://127.0.0.1:8000/api/v1/health within 60s.")
            backend_proc.terminate()
            return 1

    frontend_env = os.environ.copy()
    frontend_env["VITE_APP_PORTAL"] = "super_admin"

    frontend_cmd = [
        npm_exe,
        "run",
        "dev",
        "--",
        "--host",
        "0.0.0.0",
        "--port",
        str(SUPER_ADMIN_PORT),
        "--strictPort",
    ]

    super_admin_url = f"http://localhost:{SUPER_ADMIN_PORT}/super-admin"
    print(f"Starting SiteSense Super Admin Dashboard at {_hl_url(super_admin_url)} ...")
    print("Press Ctrl+C to stop.\n")

    frontend_proc = subprocess.Popen(
        frontend_cmd,
        cwd=str(FRONTEND_DIR),
        env=frontend_env,
    )

    if _wait_for_port("127.0.0.1", SUPER_ADMIN_PORT, frontend_proc, timeout_s=20.0):
        try:
            webbrowser.open(super_admin_url)
        except Exception:
            pass

    def shutdown(*_args) -> None:
        procs = [frontend_proc]
        if owns_backend and backend_proc is not None:
            procs.append(backend_proc)
        for proc in procs:
            if proc.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    signal.signal(signal.SIGINT, shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, shutdown)

    try:
        while True:
            if owns_backend and backend_proc is not None and backend_proc.poll() is not None:
                print(f"Backend exited with code {backend_proc.returncode}. Stopping Super Admin Dashboard...")
                shutdown()
                return backend_proc.returncode or 1
            if frontend_proc.poll() is not None:
                print(f"Super Admin Dashboard exited with code {frontend_proc.returncode}.")
                shutdown()
                return frontend_proc.returncode or 1
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nShutting down SiteSense Super Admin Dashboard...")
        shutdown()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
