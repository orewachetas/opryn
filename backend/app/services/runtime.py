from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict

import httpx

# In-memory process registry for local dev runtime instances keyed by runtime_instance_id
_RUNNING_PROCS: Dict[str, subprocess.Popen] = {}


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def start_runtime_process(
    runtime_id: str,
    cmd: str,
    cwd: Path,
    port: int,
    env_vars: dict[str, str],
) -> subprocess.Popen:
    venv_bin = str(Path(sys.executable).parent)
    safe_env = {
        "PATH": f"{venv_bin}:{os.environ.get('PATH', '/usr/local/bin:/usr/bin:/bin')}",
        "HOME": str(cwd),
        "PORT": str(port),
        "HOST": "0.0.0.0",
        **env_vars,
    }
    proc = subprocess.Popen(
        cmd,
        shell=True,
        cwd=str(cwd),
        env=safe_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    _RUNNING_PROCS[runtime_id] = proc
    return proc


def is_runtime_alive(runtime_id: str) -> bool:
    proc = _RUNNING_PROCS.get(runtime_id)
    return proc is not None and proc.poll() is None


def stop_runtime_process(runtime_id: str) -> None:
    proc = _RUNNING_PROCS.pop(runtime_id, None)
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def verify_http_health(port: int, proc: subprocess.Popen, timeout_seconds: float = 15.0) -> tuple[bool, str]:
    """Wait for the process to bind its port and respond to HTTP GET / with status < 500."""
    deadline = time.monotonic() + timeout_seconds
    url = f"http://127.0.0.1:{port}/"
    last_err = "No response"

    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out = ""
            if proc.stdout:
                out = proc.stdout.read()[:1000]
            return False, f"Process exited prematurely with code {proc.returncode}: {out}"
        try:
            with httpx.Client(timeout=2.0, follow_redirects=True, trust_env=False) as client:
                resp = client.get(url)
            if resp.status_code < 500:
                return True, f"HTTP {resp.status_code} OK on port {port}"
            last_err = f"HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            last_err = str(exc)
        time.sleep(0.4)

    return False, f"Health check timed out after {timeout_seconds}s ({last_err})"
