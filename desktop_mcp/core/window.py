"""Native Windows window inspection, enumeration, and focus control."""

from __future__ import annotations

import ctypes
from pathlib import Path
from typing import Any

import psutil
import win32con
import win32gui
import win32process

from desktop_mcp.config import get_settings
from desktop_mcp.utils.cache import get_cache
from desktop_mcp.utils.validation import ValidationError

_DWMWA_CLOAKED = 14
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_dwmapi = ctypes.windll.dwmapi
_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

# Cache pid -> (process_name, exe_path) briefly to avoid repeated kernel lookups
_PID_CACHE_TTL = 15.0


def _is_window_cloaked(hwnd: int) -> bool:
    cloaked = ctypes.c_int(0)
    res = _dwmapi.DwmGetWindowAttribute(
        ctypes.c_void_p(hwnd),
        ctypes.c_uint(_DWMWA_CLOAKED),
        ctypes.byref(cloaked),
        ctypes.sizeof(cloaked),
    )
    return res == 0 and cloaked.value != 0


def _resolve_pid_info(pid: int) -> tuple[str, str | None]:
    if pid <= 0:
        return ("unknown", None)
    cache = get_cache()
    key = f"pid:{pid}"
    cached = cache.get(key)
    if cached is not None:
        return cached

    # Fast native Win32 QueryFullProcessImageNameW (avoids psutil object overhead)
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if handle:
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = ctypes.c_ulong(512)
            if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                exe = buf.value
                name = Path(exe).name
                info = (name, exe)
                cache.set(key, info, _PID_CACHE_TTL)
                return info
        finally:
            _kernel32.CloseHandle(handle)

    try:
        proc = psutil.Process(pid)
        name = proc.name()
        try:
            exe = proc.exe()
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            exe = None
        info = (name, exe)
        cache.set(key, info, _PID_CACHE_TTL)
        return info
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return ("unknown", None)


def _describe_window(hwnd: int) -> dict[str, Any] | None:
    if not hwnd or not win32gui.IsWindow(hwnd):
        return None
    title = win32gui.GetWindowText(hwnd)
    try:
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    except Exception:
        left, top, right, bottom = 0, 0, 0, 0

    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
    except Exception:
        pid = 0

    proc_name, exe_path = _resolve_pid_info(pid)
    try:
        class_name = win32gui.GetClassName(hwnd)
    except Exception:
        class_name = ""

    is_minimized = bool(win32gui.IsIconic(hwnd))
    is_maximized = bool(_user32.IsZoomed(hwnd))
    width = max(0, right - left)
    height = max(0, bottom - top)

    return {
        "hwnd": int(hwnd),
        "title": title,
        "process_name": proc_name,
        "pid": int(pid),
        "exe_path": exe_path,
        "class_name": class_name,
        "position": {"left": int(left), "top": int(top), "right": int(right), "bottom": int(bottom)},
        "dimensions": {"width": int(width), "height": int(height)},
        "is_minimized": is_minimized,
        "is_maximized": is_maximized,
    }


def get_active_window(refresh: bool = False) -> dict[str, Any]:
    """Return active foreground window metadata with hwnd-aware short caching."""
    hwnd = int(win32gui.GetForegroundWindow() or 0)
    if hwnd == 0:
        return {
            "hwnd": 0,
            "title": "",
            "process_name": "none",
            "pid": 0,
            "exe_path": None,
            "class_name": "",
            "position": {"left": 0, "top": 0, "right": 0, "bottom": 0},
            "dimensions": {"width": 0, "height": 0},
            "is_minimized": False,
            "is_maximized": False,
        }

    cache = get_cache()
    settings = get_settings()
    cache_key = f"window:active:{hwnd}"
    if refresh:
        cache.invalidate(cache_key)

    def _build() -> dict[str, Any]:
        info = _describe_window(hwnd)
        return info or {
            "hwnd": hwnd,
            "title": "",
            "process_name": "unknown",
            "pid": 0,
            "exe_path": None,
            "class_name": "",
            "position": {"left": 0, "top": 0, "right": 0, "bottom": 0},
            "dimensions": {"width": 0, "height": 0},
            "is_minimized": False,
            "is_maximized": False,
        }

    return cache.get_or_set(cache_key, settings.window_cache_ttl_sec, _build)


def get_open_windows(
    include_minimized: bool = False,
    limit: int = 100,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """Enumerate visible top-level application windows."""
    if limit <= 0:
        raise ValidationError("limit must be positive.")

    cache = get_cache()
    settings = get_settings()
    cache_key = f"window:open:{include_minimized}:{limit}"
    if refresh:
        cache.invalidate(cache_key)

    def _enumerate() -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        fg_hwnd = int(win32gui.GetForegroundWindow() or 0)

        def _callback(hwnd: int, _: Any) -> bool:
            if len(results) >= limit:
                return False
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd)
            if not title or not title.strip():
                return True
            if _is_window_cloaked(hwnd):
                return True
            if not include_minimized and win32gui.IsIconic(hwnd):
                return True
            # Skip zero-sized invisible helper windows
            try:
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                if (right - left) <= 0 or (bottom - top) <= 0:
                    if not win32gui.IsIconic(hwnd):
                        return True
            except Exception:
                return True

            desc = _describe_window(hwnd)
            if desc is not None:
                desc["is_active"] = (hwnd == fg_hwnd)
                results.append(desc)
            return True

        win32gui.EnumWindows(_callback, None)
        return results

    return cache.get_or_set(cache_key, settings.window_cache_ttl_sec, _enumerate)


def focus_window(
    hwnd: int | None = None,
    title_contains: str | None = None,
    process_name: str | None = None,
) -> dict[str, Any]:
    """Bring a window matching hwnd, title substring, or process name to the foreground."""
    target_hwnd = hwnd
    if target_hwnd is None:
        if not title_contains and not process_name:
            raise ValidationError("Provide hwnd, title_contains, or process_name.")
        title_l = title_contains.lower() if title_contains else None
        proc_l = Path(process_name).stem.lower() if process_name else None
        for win in get_open_windows(include_minimized=True, limit=200, refresh=True):
            win_title = (win["title"] or "").lower()
            win_proc = Path(win["process_name"] or "").stem.lower()
            if title_l and title_l not in win_title:
                continue
            if proc_l and proc_l not in win_proc:
                continue
            target_hwnd = int(win["hwnd"])
            break

    if not target_hwnd or not win32gui.IsWindow(target_hwnd):
        raise LookupError("No matching open window found to focus.")

    if win32gui.IsIconic(target_hwnd):
        win32gui.ShowWindow(target_hwnd, win32con.SW_RESTORE)
    else:
        win32gui.ShowWindow(target_hwnd, win32con.SW_SHOW)

    try:
        win32gui.SetForegroundWindow(target_hwnd)
    except Exception:
        # Fallback: attach thread input briefly if Windows blocks foreground switch
        fg = win32gui.GetForegroundWindow()
        fg_tid, _ = win32process.GetWindowThreadProcessId(fg) if fg else (0, 0)
        tgt_tid, _ = win32process.GetWindowThreadProcessId(target_hwnd)
        attached = False
        try:
            if fg_tid and tgt_tid and fg_tid != tgt_tid:
                _user32.AttachThreadInput(fg_tid, tgt_tid, True)
                attached = True
            win32gui.BringWindowToTop(target_hwnd)
            win32gui.SetForegroundWindow(target_hwnd)
        finally:
            if attached:
                _user32.AttachThreadInput(fg_tid, tgt_tid, False)

    get_cache().invalidate_prefix("window:")
    get_cache().invalidate_prefix("ui:")
    return _describe_window(target_hwnd) or {"hwnd": target_hwnd}
