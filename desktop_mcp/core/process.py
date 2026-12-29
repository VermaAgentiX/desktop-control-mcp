"""Windows application launching, process management, and lifecycle control."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
import winreg
from pathlib import Path
from typing import Any

import psutil
import win32con
import win32gui
import win32process

from desktop_mcp.utils.cache import get_cache
from desktop_mcp.utils.validation import (
    CRITICAL_PROTECTED_PROCESSES,
    ApprovalRequiredError,
    PermissionDeniedError,
    ValidationError,
)

# Friendly aliases for common Windows applications
APP_ALIASES: dict[str, list[str]] = {
    "vscode": ["code.exe", "Code.exe"],
    "code": ["code.exe", "Code.exe"],
    "chrome": ["chrome.exe"],
    "google chrome": ["chrome.exe"],
    "edge": ["msedge.exe"],
    "msedge": ["msedge.exe"],
    "firefox": ["firefox.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "notepad": ["notepad.exe"],
    "calc": ["calc.exe"],
    "calculator": ["calc.exe"],
    "terminal": ["wt.exe"],
    "windows terminal": ["wt.exe"],
    "wt": ["wt.exe"],
    "powershell": ["powershell.exe"],
    "pwsh": ["pwsh.exe"],
    "cmd": ["cmd.exe"],
    "paint": ["mspaint.exe"],
    "taskmgr": ["taskmgr.exe"],
    "task manager": ["taskmgr.exe"],
}

COMMON_APP_DIRS: tuple[Path, ...] = (
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "bin",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Mozilla Firefox",
)


def _lookup_app_paths_registry(exe_name: str) -> str | None:
    subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, subkey) as key:
                val, _ = winreg.QueryValueEx(key, None)
                if val:
                    expanded = os.path.expandvars(str(val).strip('"'))
                    if Path(expanded).exists():
                        return expanded
        except OSError:
            continue
    return None


def _resolve_executable(app_path: str) -> str:
    cleaned = app_path.strip().strip('"')
    if not cleaned:
        raise ValidationError("app_path cannot be empty.")

    direct = Path(os.path.expandvars(cleaned)).expanduser()
    if direct.exists():
        return str(direct)

    lowered = cleaned.lower()
    candidates = APP_ALIASES.get(lowered, [cleaned])
    if not any(c.lower().endswith((".exe", ".bat", ".cmd", ".lnk")) for c in candidates):
        candidates = candidates + [f"{c}.exe" for c in candidates]

    for cand in candidates:
        found = shutil.which(cand)
        if found:
            return found
        reg_found = _lookup_app_paths_registry(cand if cand.lower().endswith(".exe") else f"{cand}.exe")
        if reg_found:
            return reg_found
        for base_dir in COMMON_APP_DIRS:
            if not str(base_dir):
                continue
            probe = base_dir / cand
            if probe.exists():
                return str(probe)

    raise FileNotFoundError(f"Could not locate application '{app_path}'. Provide full executable path or valid app name.")


def _parse_arguments(arguments: str | list[str] | None) -> list[str]:
    if arguments is None:
        return []
    if isinstance(arguments, list):
        return [str(a) for a in arguments]
    return shlex.split(str(arguments), posix=False)


def _find_window_for_pid(pid: int) -> int | None:
    matched: list[int] = []

    def _cb(hwnd: int, _: Any) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        if not win32gui.GetWindowText(hwnd):
            return True
        try:
            _, wpid = win32process.GetWindowThreadProcessId(hwnd)
            if wpid == pid:
                matched.append(hwnd)
                return False
        except Exception:
            pass
        return True

    win32gui.EnumWindows(_cb, None)
    return matched[0] if matched else None


def open_application(
    app_path: str,
    arguments: str | list[str] | None = None,
    working_dir: str | None = None,
    wait_for_window: bool = False,
    timeout_sec: float = 8.0,
) -> dict[str, Any]:
    """Launch an application or executable detached without blocking."""
    resolved = _resolve_executable(app_path)
    args = _parse_arguments(arguments)

    cwd: str | None = None
    if working_dir:
        cwd_path = Path(working_dir).expanduser().resolve()
        if not cwd_path.is_dir():
            raise ValidationError(f"working_dir does not exist: '{cwd_path}'.")
        cwd = str(cwd_path)

    creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    if resolved.lower().endswith((".bat", ".cmd")):
        cmd = ["cmd.exe", "/c", resolved, *args]
    else:
        cmd = [resolved, *args]

    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
        shell=False,
    )

    hwnd: int | None = None
    if wait_for_window:
        deadline = time.monotonic() + max(0.5, min(30.0, timeout_sec))
        while time.monotonic() < deadline:
            hwnd = _find_window_for_pid(proc.pid)
            if hwnd is not None:
                break
            if proc.poll() is not None:
                break
            time.sleep(0.1)

    get_cache().invalidate_prefix("window:")
    get_cache().invalidate_prefix("ui:")

    return {
        "pid": proc.pid,
        "executable": resolved,
        "arguments": args,
        "hwnd": hwnd,
        "running": proc.poll() is None,
    }


def close_application(
    process_name: str,
    force: bool = False,
    confirm: bool = False,
) -> dict[str, Any]:
    """Gracefully close (or force-kill when confirmed) processes matching process_name."""
    raw = process_name.strip()
    if not raw:
        raise ValidationError("process_name cannot be empty.")

    target_norm = raw.lower()
    if not target_norm.endswith(".exe"):
        target_exe = f"{target_norm}.exe"
    else:
        target_exe = target_norm

    if target_exe in CRITICAL_PROTECTED_PROCESSES or target_norm in CRITICAL_PROTECTED_PROCESSES:
        raise PermissionDeniedError(
            f"Refusing to terminate protected Windows system process '{process_name}'."
        )

    if force and not confirm:
        raise ApprovalRequiredError(
            f"Force-closing '{process_name}' requires confirm=True."
        )

    matched_procs: list[psutil.Process] = []
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            pname = (proc.info.get("name") or "").lower()
            if pname == target_exe or pname == target_norm:
                matched_procs.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if not matched_procs:
        return {"process_name": process_name, "matched": 0, "closed": 0, "pids": []}

    pids = {p.pid for p in matched_procs}
    # First send WM_CLOSE to visible windows belonging to target PIDs
    if not force:
        def _close_win(hwnd: int, _: Any) -> bool:
            try:
                _, wpid = win32process.GetWindowThreadProcessId(hwnd)
                if wpid in pids and win32gui.IsWindowVisible(hwnd):
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass
            return True

        win32gui.EnumWindows(_close_win, None)
        gone, alive = psutil.wait_procs(matched_procs, timeout=2.0)
    else:
        gone, alive = [], matched_procs

    closed_pids = [p.pid for p in gone]
    for proc in alive:
        try:
            if force:
                proc.kill()
            else:
                proc.terminate()
            closed_pids.append(proc.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    get_cache().invalidate_prefix("window:")
    get_cache().invalidate_prefix("ui:")

    return {
        "process_name": process_name,
        "matched": len(matched_procs),
        "closed": len(closed_pids),
        "pids": closed_pids,
        "force": force,
    }


def get_running_processes(
    limit: int = 80,
    sort_by: str = "memory",
    filter_name: str | None = None,
) -> list[dict[str, Any]]:
    """List running processes sorted by memory or CPU usage."""
    if limit <= 0 or limit > 500:
        raise ValidationError("limit must be between 1 and 500.")
    sort_norm = sort_by.strip().lower()
    if sort_norm not in ("memory", "cpu", "pid", "name"):
        raise ValidationError("sort_by must be one of: memory, cpu, pid, name.")

    flt = filter_name.lower().strip() if filter_name else None
    items: list[dict[str, Any]] = []
    for proc in psutil.process_iter(["pid", "name", "status", "memory_info", "cpu_percent", "num_threads"]):
        try:
            info = proc.info
            name = info.get("name") or ""
            if flt and flt not in name.lower():
                continue
            mem = info.get("memory_info")
            rss_mb = round((mem.rss / (1024 * 1024)), 2) if mem else 0.0
            items.append(
                {
                    "pid": int(info["pid"]),
                    "name": name,
                    "status": info.get("status") or "",
                    "memory_mb": rss_mb,
                    "cpu_percent": round(float(info.get("cpu_percent") or 0.0), 2),
                    "threads": int(info.get("num_threads") or 0),
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    key_map = {
        "memory": lambda p: p["memory_mb"],
        "cpu": lambda p: p["cpu_percent"],
        "pid": lambda p: p["pid"],
        "name": lambda p: p["name"].lower(),
    }
    items.sort(key=key_map[sort_norm], reverse=(sort_norm in ("memory", "cpu")))
    return items[:limit]


def get_process_info(process_name: str) -> dict[str, Any]:
    """Return detailed metrics for all running instances matching process_name."""
    raw = process_name.strip().lower()
    if not raw:
        raise ValidationError("process_name cannot be empty.")
    exe_name = raw if raw.endswith(".exe") else f"{raw}.exe"

    instances: list[dict[str, Any]] = []
    total_mem_mb = 0.0
    for proc in psutil.process_iter(["pid", "name", "status", "memory_info", "create_time", "num_threads", "exe"]):
        try:
            pname = (proc.info.get("name") or "").lower()
            if pname not in (raw, exe_name):
                continue
            mem = proc.info.get("memory_info")
            rss_mb = round(mem.rss / (1024 * 1024), 2) if mem else 0.0
            total_mem_mb += rss_mb
            try:
                cmdline = proc.cmdline()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                cmdline = []
            instances.append(
                {
                    "pid": int(proc.info["pid"]),
                    "name": proc.info.get("name"),
                    "status": proc.info.get("status"),
                    "memory_mb": rss_mb,
                    "threads": int(proc.info.get("num_threads") or 0),
                    "exe": proc.info.get("exe"),
                    "cmdline": cmdline[:10],
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    return {
        "process_name": process_name,
        "running": len(instances) > 0,
        "instance_count": len(instances),
        "total_memory_mb": round(total_mem_mb, 2),
        "instances": instances,
    }
