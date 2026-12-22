"""Launch both SiteSense backend (FastAPI) and frontend (Vite) from a single command."""

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"


def _has_backend_runtime(python_exe: str) -> bool:
    """Return True if the target Python interpreter can import core backend dependencies."""
    try:
        res = subprocess.run(
            [python_exe, "-c", "import uvicorn, fastapi"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        return res.returncode == 0
    except Exception:
        return False


def _resolve_backend_python() -> Tuple[str, Optional[Path]]:
    """Select an interpreter with backend dependencies installed (venv first, then base/system Python)."""
    for base_dir in (ROOT_DIR, BACKEND_DIR):
        for folder in ("venv", ".venv"):
            venv_dir = base_dir / folder
            venv_python = (
                venv_dir / "Scripts" / "python.exe"
                if os.name == "nt"
                else venv_dir / "bin" / "python"
            )
            if venv_python.is_file() and _has_backend_runtime(str(venv_python)):
                return str(venv_python), venv_dir

    base_dir = Path(sys.base_prefix)
    base_candidates = (
        [base_dir / "python.exe", base_dir / "Scripts" / "python.exe"]
        if os.name == "nt"
        else [base_dir / "bin" / "python3", base_dir / "bin" / "python"]
    )
    for cand in [Path(sys.executable), *base_candidates]:
        if cand.is_file() and _has_backend_runtime(str(cand)):
            return str(cand), None

    return sys.executable, None


def _is_port_open(host: str, port: int) -> bool:
    """Return True if a TCP service is already listening on host:port."""
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _wait_for_port(host: str, port: int, proc: subprocess.Popen, timeout_s: float = 180.0) -> bool:
    """Wait until TCP port accepts connections or backend exits."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        if _is_port_open(host, port):
            return True
        time.sleep(0.25)
    return False


def _terminate_proc_tree(proc: subprocess.Popen | None) -> None:
    """Terminate a child process and its full Windows/POSIX subprocess tree cleanly."""
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        return

    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _hl_url(url: str) -> str:
    return f"\x1b[1;4;96m{url}\x1b[0m"


def main() -> int:
    if os.name == "nt":
        os.system("")
    for label, port in (("Backend API", 8000), ("Frontend dev server", 5173)):
        if _is_port_open("127.0.0.1", port):
            hint = (
                f"find PID with `netstat -ano | findstr :{port}` and run `taskkill /F /T /PID <PID>`"
                if os.name == "nt"
                else f"run `lsof -ti :{port} | xargs -r kill -9`"
            )
            print(
                f"Error: {label} port {port} is already in use by an existing process.\n"
                f"Stop the lingering process first (e.g. {hint}), then re-run `python start.py`."
            )
            return 1

    npm_exe = "npm.cmd" if os.name == "nt" else "npm"
    backend_python, venv_dir = _resolve_backend_python()

    backend_env = os.environ.copy()
    backend_env["SITESENSE_COLOR_LOGS"] = "1"
    backend_env["PYTHONUNBUFFERED"] = "1"
    backend_env["TQDM_DISABLE"] = "1"
    backend_env["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    backend_env["TRANSFORMERS_VERBOSITY"] = "error"
    if venv_dir is not None:
        venv_bin = venv_dir / ("Scripts" if os.name == "nt" else "bin")
        backend_env["VIRTUAL_ENV"] = str(venv_dir)
        backend_env["PATH"] = f"{venv_bin}{os.pathsep}{backend_env.get('PATH', '')}"
    else:
        backend_env.pop("VIRTUAL_ENV", None)

    backend_cmd = [backend_python, "run.py"]
    frontend_cmd = [npm_exe, "run", "dev", "--", "--host", "0.0.0.0", "--clearScreen", "false", "--logLevel", "warn"]

    print("\x1b[1;36mSiteSense Platform Launching\x1b[0m")
    print(f"  * Frontend App : {_hl_url('http://localhost:5173')}")
    print(f"  * Backend API  : {_hl_url('http://localhost:8000')}")
    print(f"  * Python       : {backend_python}")
    print("Press Ctrl+C to stop both services.\n")

    popen_kwargs = {"start_new_session": True} if os.name != "nt" else {}
    backend_proc: Optional[subprocess.Popen] = None
    frontend_proc: Optional[subprocess.Popen] = None
    shutting_down = False

    def shutdown(*_args) -> None:
        nonlocal shutting_down
        shutting_down = True
        _terminate_proc_tree(frontend_proc)
        _terminate_proc_tree(backend_proc)

    signal.signal(signal.SIGINT, shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, shutdown)

    try:
        backend_proc = subprocess.Popen(
            backend_cmd, cwd=str(BACKEND_DIR), env=backend_env, **popen_kwargs
        )
        ready = _wait_for_port("127.0.0.1", 8000, backend_proc, timeout_s=180.0)
        if shutting_down:
            print("\nShutting down SiteSense services...")
            shutdown()
            return 0
        if backend_proc.poll() is not None:
            _terminate_proc_tree(backend_proc)
            print(f"Backend exited with code {backend_proc.returncode} during startup.")
            return backend_proc.returncode or 1
        if not ready:
            print(
                "Error: Backend API did not open port 8000 within 180s (check import/startup errors above).\n"
                "Stopping backend and aborting startup."
            )
            _terminate_proc_tree(backend_proc)
            return 1
        frontend_proc = subprocess.Popen(frontend_cmd, cwd=str(FRONTEND_DIR), **popen_kwargs)
        if _wait_for_port("127.0.0.1", 5173, frontend_proc, timeout_s=45.0):
            print(
                f"\x1b[1;92m[READY]\x1b[0m Open Frontend: {_hl_url('http://localhost:5173')}  |  "
                f"Backend: {_hl_url('http://localhost:8000')}\n"
            )

        while not shutting_down:
            if backend_proc.poll() is not None:
                if shutting_down:
                    break
                print(f"Backend exited with code {backend_proc.returncode}. Stopping frontend...")
                shutdown()
                return backend_proc.returncode or 1
            if frontend_proc.poll() is not None:
                if shutting_down:
                    break
                print(f"Frontend exited with code {frontend_proc.returncode}. Stopping backend...")
                shutdown()
                return frontend_proc.returncode or 1
            time.sleep(0.5)
        print("\nShutting down SiteSense services...")
        shutdown()
        return 0
    except KeyboardInterrupt:
        print("\nShutting down SiteSense services...")
        shutdown()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
