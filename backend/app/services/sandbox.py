from __future__ import annotations

import os
import resource
import shutil
import subprocess
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.core.config import get_settings


@dataclass
class SandboxLimits:
    cpu_cores: float = 1.0
    memory_mb: int = 512
    disk_mb: int = 1024
    pids_max: int = 128
    timeout_seconds: int = 180
    allow_network: bool = True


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
        limits: SandboxLimits | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> CommandResult:
        """Execute a command inside the sandbox and stream output lines."""


class GVisorSandboxProvider(SandboxProvider):
    """Production container sandbox using Docker/containerd with gVisor (`runsc`) runtime."""

    is_production_isolated: bool = True

    @staticmethod
    def is_available() -> bool:
        return shutil.which("docker") is not None and shutil.which("runsc") is not None

    def run_command(
        self,
        cmd: str,
        cwd: Path,
        env: dict[str, str],
        limits: SandboxLimits | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> CommandResult:
        lim = limits or SandboxLimits()
        start = time.monotonic()
        docker_cmd = [
            "docker", "run", "--rm",
            "--runtime=runsc",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--cpus={lim.cpu_cores}",
            f"--memory={lim.memory_mb}m",
            f"--pids-limit={lim.pids_max}",
            "--user=1000:1000",
            "-v", f"{cwd}:/workspace:rw",
            "-w", "/workspace",
        ]
        if not lim.allow_network:
            docker_cmd.append("--network=none")
        for k, v in env.items():
            docker_cmd.extend(["-e", f"{k}={v}"])
        docker_cmd.extend(["node:20-slim", "sh", "-c", cmd])

        proc = subprocess.Popen(
            docker_cmd,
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
            exit_code = proc.wait(timeout=lim.timeout_seconds)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            lines.append(f"[SANDBOX] Timed out after {lim.timeout_seconds}s")
            exit_code = 124
        return CommandResult(exit_code=exit_code, duration_ms=int((time.monotonic() - start) * 1000), output="\n".join(lines))


class FirecrackerSandboxProvider(SandboxProvider):
    """Hardware-virtualized microVM sandbox adapter (KVM + Firecracker)."""

    is_production_isolated: bool = True

    @staticmethod
    def is_available() -> bool:
        return shutil.which("firecracker") is not None and Path("/dev/kvm").exists()

    def run_command(
        self,
        cmd: str,
        cwd: Path,
        env: dict[str, str],
        limits: SandboxLimits | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> CommandResult:
        raise NotImplementedError("Firecracker microVM runner requires KVM + rootfs image on Linux host.")


class LocalDevSandboxProvider(SandboxProvider):
    """
    Development-only subprocess sandbox adapter with POSIX rlimits.
    NOT production-secure for arbitrary untrusted public workloads.
    """

    is_production_isolated: bool = False

    def run_command(
        self,
        cmd: str,
        cwd: Path,
        env: dict[str, str],
        limits: SandboxLimits | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> CommandResult:
        lim = limits or SandboxLimits()
        start = time.monotonic()
        safe_env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(cwd),
            "TMPDIR": str(cwd),
            **env,
        }

        def _apply_rlimits() -> None:
            try:
                resource.setrlimit(resource.RLIMIT_CPU, (lim.timeout_seconds, lim.timeout_seconds))
            except (ValueError, OSError):
                pass

        proc = subprocess.Popen(
            cmd,
            shell=True,
            cwd=str(cwd),
            env=safe_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            preexec_fn=_apply_rlimits,
        )

        lines: list[str] = []
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                lines.append(line)
                if on_line:
                    on_line(line)
            exit_code = proc.wait(timeout=lim.timeout_seconds)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            lines.append(f"[SANDBOX] Command timed out after {lim.timeout_seconds}s")
            if on_line:
                on_line(lines[-1])
            exit_code = 124

        duration_ms = int((time.monotonic() - start) * 1000)
        return CommandResult(exit_code=exit_code, duration_ms=duration_ms, output="\n".join(lines))


def get_sandbox_provider() -> SandboxProvider:
    mode = get_settings().sandbox_mode
    if mode == "firecracker" and FirecrackerSandboxProvider.is_available():
        return FirecrackerSandboxProvider()
    if mode == "gvisor" and GVisorSandboxProvider.is_available():
        return GVisorSandboxProvider()
    return LocalDevSandboxProvider()
