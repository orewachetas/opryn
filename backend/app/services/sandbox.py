from __future__ import annotations

import os
import subprocess
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass
class CommandResult:
    exit_code: int
    duration_ms: int
    output: str


class SandboxProvider(ABC):
    """Abstraction boundary for isolated build/execution sandboxes (Firecracker/gVisor/LocalDev)."""

    is_production_isolated: bool = False

    @abstractmethod
    def run_command(
        self,
        cmd: str,
        cwd: Path,
        env: dict[str, str],
        timeout_seconds: int = 180,
        on_line: Callable[[str], None] | None = None,
    ) -> CommandResult:
        """Execute a command inside the sandbox and stream output lines."""


class LocalDevSandboxProvider(SandboxProvider):
    """
    Development-only subprocess sandbox adapter used when Firecracker/gVisor is unavailable.
    NOT production-secure for arbitrary untrusted public workloads.
    """

    is_production_isolated: bool = False

    def run_command(
        self,
        cmd: str,
        cwd: Path,
        env: dict[str, str],
        timeout_seconds: int = 180,
        on_line: Callable[[str], None] | None = None,
    ) -> CommandResult:
        start = time.monotonic()
        safe_env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(cwd),
            "TMPDIR": str(cwd),
            **env,
        }

        proc = subprocess.Popen(
            cmd,
            shell=True,
            cwd=str(cwd),
            env=safe_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        lines: list[str] = []
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                lines.append(line)
                if on_line:
                    on_line(line)
            exit_code = proc.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            lines.append(f"[SANDBOX] Command timed out after {timeout_seconds}s")
            if on_line:
                on_line(lines[-1])
            exit_code = 124

        duration_ms = int((time.monotonic() - start) * 1000)
        return CommandResult(exit_code=exit_code, duration_ms=duration_ms, output="\n".join(lines))


def get_sandbox_provider() -> SandboxProvider:
    return LocalDevSandboxProvider()
