"""Launch both SiteSense backend (FastAPI) and frontend (Vite) from a single command."""

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"


def _wait_for_port(host: str, port: int, proc: subprocess.Popen, timeout_s: float = 45.0) -> bool:
    """Wait until TCP port accepts connections or backend exits."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.25)
    return False


def main() -> int:
    npm_exe = "npm.cmd" if os.name == "nt" else "npm"

    backend_cmd = [sys.executable, "run.py"]
    frontend_cmd = [npm_exe, "run", "dev", "--", "--host", "0.0.0.0"]

    print("Starting SiteSense Backend (http://localhost:8000) and Frontend (http://localhost:5173)...")
    print("Press Ctrl+C to stop both services.\n")

    backend_proc = subprocess.Popen(backend_cmd, cwd=str(BACKEND_DIR))
    print("Waiting for backend API on http://localhost:8000 before starting frontend...")
    ready = _wait_for_port("127.0.0.1", 8000, backend_proc, timeout_s=45.0)
    if backend_proc.poll() is not None:
        print(f"Backend exited with code {backend_proc.returncode} during startup.")
        return backend_proc.returncode or 1
    if not ready:
        print("Warning: Backend port 8000 not open yet; starting frontend anyway.")
    frontend_proc = subprocess.Popen(frontend_cmd, cwd=str(FRONTEND_DIR))

    def shutdown(*_args) -> None:
        for proc in (frontend_proc, backend_proc):
            if proc.poll() is None:
                proc.terminate()
        for proc in (frontend_proc, backend_proc):
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    signal.signal(signal.SIGINT, shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, shutdown)

    try:
        while True:
            if backend_proc.poll() is not None:
                print(f"Backend exited with code {backend_proc.returncode}. Stopping frontend...")
                shutdown()
                return backend_proc.returncode or 1
            if frontend_proc.poll() is not None:
                print(f"Frontend exited with code {frontend_proc.returncode}. Stopping backend...")
                shutdown()
                return frontend_proc.returncode or 1
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nShutting down SiteSense services...")
        shutdown()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
