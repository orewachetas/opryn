from __future__ import annotations

import hashlib
import io
import shutil
import zipfile
from pathlib import Path

from fastapi import HTTPException, status

from app.core.config import get_settings


def get_project_source_dir(project_id: str) -> Path:
    root = Path(get_settings().workspace_root) / "projects" / project_id / "source"
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_deployment_work_dir(deployment_id: str) -> Path:
    root = Path(get_settings().workspace_root) / "deployments" / deployment_id
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_artifacts_dir() -> Path:
    root = Path(get_settings().workspace_root) / "artifacts"
    root.mkdir(parents=True, exist_ok=True)
    return root


def extract_zip_safely(raw_bytes: bytes, dest_dir: Path, max_bytes: int) -> Path:
    """Extract a ZIP archive safely with zip-slip, symlink, and size-bomb protection."""
    if len(raw_bytes) > max_bytes:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="ZIP archive exceeds limit")

    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid ZIP archive") from exc

    total_uncompressed = 0
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            total_uncompressed += info.file_size
            if total_uncompressed > max_bytes * 4:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Archive expands beyond safe limit")

            target = (dest_dir / info.filename).resolve()
            if not str(target).startswith(str(dest_dir.resolve())):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsafe path in ZIP archive")

            # Reject symlinks
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)

    entries = [p for p in dest_dir.iterdir() if p.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        for child in inner.iterdir():
            shutil.move(str(child), str(dest_dir / child.name))
        inner.rmdir()

    return dest_dir


def compute_directory_digest(directory: Path) -> str:
    """Compute a deterministic SHA-256 digest over all files in an artifact directory."""
    hasher = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        if any(part in {".git", "node_modules", "__pycache__", ".venv"} for part in path.parts):
            continue
        rel = path.relative_to(directory).as_posix()
        hasher.update(rel.encode("utf-8"))
        with open(path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
    return f"sha256:{hasher.hexdigest()}"
