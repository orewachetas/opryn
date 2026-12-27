from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class AnalysisResult:
    runtime: str = "unknown"
    framework: str = "unknown"
    package_manager: str | None = None
    build_command: str | None = None
    start_command: str | None = None
    port: int = 8000
    detected_env_keys: list[str] = field(default_factory=list)
    has_dockerfile: bool = False
    warnings: list[str] = field(default_factory=list)


_ENV_PATTERN = re.compile(
    r"""(?:process\.env\.|os\.getenv\(\s*['"]|os\.environ\[['"]|import\.meta\.env\.)([A-Z][A-Z0-9_]{1,64})"""
)


def _scan_env_keys(root: Path) -> list[str]:
    keys: set[str] = set()
    for ext in ("*.py", "*.js", "*.ts", "*.tsx", "*.jsx", "*.env.example"):
        for path in root.rglob(ext):
            if any(part in {"node_modules", ".venv", "venv", ".git", "dist"} for part in path.parts):
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if path.name == ".env.example":
                for line in content.splitlines():
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        keys.add(line.split("=", 1)[0].strip())
            else:
                keys.update(_ENV_PATTERN.findall(content))
    keys.discard("PORT")
    return sorted(keys)[:50]


def analyze_workspace(workspace_dir: Path) -> AnalysisResult:
    """Inspect a project directory to infer runtime, framework, commands, port, and env keys."""
    result = AnalysisResult()
    result.has_dockerfile = (workspace_dir / "Dockerfile").is_file()
    result.detected_env_keys = _scan_env_keys(workspace_dir)

    pkg_json_path = workspace_dir / "package.json"
    req_txt_path = workspace_dir / "requirements.txt"
    pyproject_path = workspace_dir / "pyproject.toml"

    if pkg_json_path.is_file():
        result.runtime = "Node.js 20"
        if (workspace_dir / "pnpm-lock.yaml").is_file():
            result.package_manager = "pnpm"
        elif (workspace_dir / "yarn.lock").is_file():
            result.package_manager = "yarn"
        elif (workspace_dir / "bun.lockb").is_file() or (workspace_dir / "bun.lock").is_file():
            result.package_manager = "bun"
        else:
            result.package_manager = "npm"

        try:
            pkg = json.loads(pkg_json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pkg = {}

        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        scripts = pkg.get("scripts", {})

        if "next" in deps:
            result.framework = "Next.js"
            result.build_command = f"{result.package_manager} run build"
            result.start_command = f"{result.package_manager} run start"
            result.port = 3000
        elif "vite" in deps and (workspace_dir / "backend" / "requirements.txt").is_file():
            result.runtime = "Full-Stack (Node + Python)"
            result.framework = "React + FastAPI"
            result.build_command = f"{result.package_manager} run build"
            result.start_command = "uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port $PORT"
            result.port = 8000
        elif "vite" in deps:
            result.framework = "React + Vite" if "react" in deps else "Vite"
            result.build_command = f"{result.package_manager} run build"
            result.start_command = "python3 -m http.server $PORT --directory dist --bind 0.0.0.0"
            result.port = 4173
        elif "express" in deps:
            result.framework = "Express"
            result.build_command = f"{result.package_manager} run build" if "build" in scripts else None
            if "start" in scripts:
                result.start_command = f"{result.package_manager} run start"
            elif (workspace_dir / "server.js").is_file():
                result.start_command = "node server.js"
            elif (workspace_dir / "index.js").is_file():
                result.start_command = "node index.js"
            result.port = 3000
        else:
            result.framework = "Node.js"
            result.build_command = f"{result.package_manager} run build" if "build" in scripts else None
            result.start_command = f"{result.package_manager} run start" if "start" in scripts else "node index.js"
            result.port = 3000

        if not result.start_command:
            result.warnings.append("No start script detected in package.json; sandbox will infer entrypoint.")
        return result

    if req_txt_path.is_file() or pyproject_path.is_file():
        result.runtime = "Python 3.12"
        result.package_manager = "pip" if req_txt_path.is_file() else "uv"
        result.build_command = "pip install -r requirements.txt" if req_txt_path.is_file() else "pip install ."

        dep_text = ""
        if req_txt_path.is_file():
            dep_text += req_txt_path.read_text(encoding="utf-8", errors="ignore").lower()
        if pyproject_path.is_file():
            dep_text += "\n" + pyproject_path.read_text(encoding="utf-8", errors="ignore").lower()

        entry_module = "main"
        for candidate in ("main.py", "app.py", "app/main.py", "src/main.py"):
            if (workspace_dir / candidate).is_file():
                entry_module = candidate[:-3].replace("/", ".")
                break

        if "fastapi" in dep_text:
            result.framework = "FastAPI"
            result.start_command = f"uvicorn {entry_module}:app --host 0.0.0.0 --port $PORT"
            result.port = 8000
        elif "flask" in dep_text:
            result.framework = "Flask"
            result.start_command = f"gunicorn {entry_module}:app --bind 0.0.0.0:$PORT"
            result.port = 8000
        else:
            result.framework = "Python"
            result.start_command = f"python {entry_module.replace('.', '/')}.py"
            result.port = 8000
        return result

    if (workspace_dir / "index.html").is_file():
        result.runtime = "Static"
        result.framework = "Static HTML"
        result.start_command = "python3 -m http.server $PORT --bind 0.0.0.0"
        result.port = 8080
        return result

    result.warnings.append("Could not auto-detect runtime; manual configuration may be required.")
    return result
