"""Sandboxed filesystem operations restricted to configured permitted directories."""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from desktop_mcp.utils.validation import (
    ApprovalRequiredError,
    PermissionDeniedError,
    ValidationError,
    is_permitted_root,
    validate_path,
)


def list_directory(
    path: str,
    include_hidden: bool = False,
    limit: int = 200,
) -> dict[str, Any]:
    """List files and subdirectories inside a permitted directory."""
    if limit <= 0 or limit > 2000:
        raise ValidationError("limit must be between 1 and 2000.")
    target = validate_path(path, must_exist=True)
    if not target.is_dir():
        raise NotADirectoryError(f"Path is not a directory: '{target}'.")

    entries: list[dict[str, Any]] = []
    truncated = False
    for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if not include_hidden and entry.name.startswith("."):
            continue
        if len(entries) >= limit:
            truncated = True
            break
        try:
            stat = entry.stat()
            entries.append(
                {
                    "name": entry.name,
                    "path": str(entry),
                    "is_dir": entry.is_dir(),
                    "size_bytes": 0 if entry.is_dir() else int(stat.st_size),
                    "modified_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                }
            )
        except OSError:
            continue

    return {
        "path": str(target),
        "count": len(entries),
        "truncated": truncated,
        "entries": entries,
    }


def read_file(
    path: str,
    max_bytes: int = 262144,
    encoding: str = "utf-8",
) -> dict[str, Any]:
    """Read text content from a permitted file with size bounding."""
    if max_bytes <= 0 or max_bytes > 5_242_880:
        raise ValidationError("max_bytes must be between 1 and 5242880 (5 MB).")
    target = validate_path(path, must_exist=True)
    if not target.is_file():
        raise IsADirectoryError(f"Path is not a regular file: '{target}'.")

    total_size = target.stat().st_size
    with target.open("rb") as fh:
        raw = fh.read(max_bytes)

    truncated = total_size > len(raw)
    try:
        content = raw.decode(encoding)
    except UnicodeDecodeError:
        content = raw.decode(encoding, errors="replace")

    return {
        "path": str(target),
        "size_bytes": int(total_size),
        "read_bytes": len(raw),
        "truncated": truncated,
        "content": content,
    }


def create_directory(path: str) -> dict[str, Any]:
    """Create a directory (and missing parents) inside permitted directories."""
    target = validate_path(path, must_exist=False)
    existed = target.exists()
    if existed and not target.is_dir():
        raise FileExistsError(f"A file already exists at '{target}'.")
    target.mkdir(parents=True, exist_ok=True)
    return {
        "path": str(target),
        "created": not existed,
        "exists": target.is_dir(),
    }


def move_file(
    source: str,
    destination: str,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Move or rename a file or directory within permitted directories."""
    src = validate_path(source, must_exist=True)
    dst = validate_path(destination, must_exist=False)
    if is_permitted_root(src):
        raise PermissionDeniedError(f"Refusing to move protected root directory '{src}'.")
    if dst.exists() and dst.is_dir() and src.is_file():
        dst = validate_path(dst / src.name, must_exist=False)
    if dst.exists():
        if not overwrite:
            raise FileExistsError(f"Destination already exists: '{dst}'. Set overwrite=True to replace.")
        if dst.is_dir():
            raise IsADirectoryError(f"Cannot overwrite directory '{dst}'.")
        dst.unlink()
    dst.parent.mkdir(parents=True, exist_ok=True)
    moved = shutil.move(str(src), str(dst))
    return {"source": str(src), "destination": str(Path(moved).resolve())}


def copy_file(
    source: str,
    destination: str,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Copy a file (or directory tree) within permitted directories."""
    src = validate_path(source, must_exist=True)
    dst = validate_path(destination, must_exist=False)
    if src.is_file():
        if dst.exists() and dst.is_dir():
            dst = validate_path(dst / src.name, must_exist=False)
        if dst.exists() and not overwrite:
            raise FileExistsError(f"Destination already exists: '{dst}'. Set overwrite=True to replace.")
        dst.parent.mkdir(parents=True, exist_ok=True)
        copied = shutil.copy2(str(src), str(dst))
        return {"source": str(src), "destination": str(Path(copied).resolve()), "is_dir": False}

    if dst.exists():
        if not overwrite:
            raise FileExistsError(f"Destination directory already exists: '{dst}'.")
        shutil.copytree(str(src), str(dst), dirs_exist_ok=True)
    else:
        shutil.copytree(str(src), str(dst))
    return {"source": str(src), "destination": str(dst), "is_dir": True}


def delete_file(path: str, confirm: bool = False) -> dict[str, Any]:
    """Delete a file or directory inside permitted directories (requires explicit confirm=True)."""
    target = validate_path(path, must_exist=True)
    if is_permitted_root(target):
        raise PermissionDeniedError(f"Refusing to delete protected root directory '{target}'.")
    if not confirm:
        raise ApprovalRequiredError(
            f"Deleting '{target}' requires explicit confirm=True."
        )

    is_dir = target.is_dir()
    if is_dir:
        shutil.rmtree(target)
    else:
        target.unlink()
    return {"path": str(target), "deleted": True, "was_dir": is_dir}
