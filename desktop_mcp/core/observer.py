"""Event-driven and adaptive lightweight desktop observation service."""

from __future__ import annotations

import ctypes
import threading
import time
from collections import deque
from ctypes import wintypes
from datetime import datetime, timezone
from typing import Any

import psutil
import win32gui

from desktop_mcp.config import get_settings
from desktop_mcp.core import screen as screen_core
from desktop_mcp.core import window as window_core
from desktop_mcp.core.context import get_visual_context
from desktop_mcp.utils.cache import get_cache

_EVENT_SYSTEM_FOREGROUND = 0x0003
_EVENT_OBJECT_LOCATIONCHANGE = 0x800B
_WINEVENT_OUTOFCONTEXT = 0x0000
_WINEVENT_SKIPOWNPROCESS = 0x0002
_PM_REMOVE = 0x0001
_WM_QUIT = 0x0012

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
_WINEVENTPROC = ctypes.WINFUNCTYPE(
    None,
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.HWND,
    wintypes.LONG,
    wintypes.LONG,
    wintypes.DWORD,
    wintypes.DWORD,
)


class DesktopObserver:
    """Tracks foreground switches (WinEventHook + fallback poll), process events, and changed ROIs."""

    def __init__(self, max_events: int = 200) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._hook_thread: threading.Thread | None = None
        self._hook_tid: int = 0
        self._hook_active = False
        self._running = False
        self._interval_sec = get_settings().observation_interval_sec
        self._detect_screen_changes = False
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._last_hwnd: int = 0
        self._last_title: str = ""
        self._last_pids: set[int] = set()
        self._last_dhash: int | None = None
        self._last_activity_ts: float = time.monotonic()
        self._started_at: float | None = None

    @property
    def is_running(self) -> bool:
        return self._running and self._thread is not None and self._thread.is_alive()

    def mark_activity(self) -> None:
        """Signal recent agent/user interaction so adaptive screen diffing wakes immediately."""
        self._last_activity_ts = time.monotonic()

    def start(
        self,
        interval_sec: float | None = None,
        detect_screen_changes: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            if interval_sec is not None:
                self._interval_sec = max(0.1, min(30.0, float(interval_sec)))
            self._detect_screen_changes = detect_screen_changes
            if self.is_running:
                return self.status()

            self._stop_event.clear()
            self._last_hwnd = int(win32gui.GetForegroundWindow() or 0)
            self._last_title = win32gui.GetWindowText(self._last_hwnd) if self._last_hwnd else ""
            if self._last_hwnd:
                try:
                    get_visual_context().sync_active_window(window_core.get_active_window(refresh=True))
                except Exception:
                    pass
            self._last_pids = set(psutil.pids())
            self._last_dhash = screen_core.capture_dhash() if detect_screen_changes else None
            self._last_activity_ts = time.monotonic()
            self._started_at = time.monotonic()
            self._running = True

            self._thread = threading.Thread(
                target=self._loop,
                name="desktop-mcp-observer",
                daemon=True,
            )
            self._thread.start()

            self._hook_thread = threading.Thread(
                target=self._win_event_loop,
                name="desktop-mcp-winevent",
                daemon=True,
            )
            self._hook_thread.start()
            return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._running = False
            self._stop_event.set()
            thread = self._thread
            hook_thread = self._hook_thread
            hook_tid = self._hook_tid

        if hook_tid:
            try:
                _user32.PostThreadMessageW(hook_tid, _WM_QUIT, 0, 0)
            except Exception:
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        if hook_thread is not None and hook_thread.is_alive():
            hook_thread.join(timeout=1.0)
        with self._lock:
            self._thread = None
            self._hook_thread = None
            self._hook_tid = 0
            self._hook_active = False
            return self.status()

    def status(self) -> dict[str, Any]:
        return {
            "running": self.is_running,
            "win_event_hook_active": self._hook_active,
            "interval_sec": self._interval_sec,
            "detect_screen_changes": self._detect_screen_changes,
            "buffered_events": len(self._events),
            "uptime_sec": round(time.monotonic() - self._started_at, 2) if self._started_at and self.is_running else 0.0,
        }

    def get_events(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._events)
        return items[-max(1, min(200, limit)) :]

    def get_desktop_state(self) -> dict[str, Any]:
        active = window_core.get_active_window()
        get_visual_context().sync_active_window(active)
        screen_info = screen_core.get_screen_info()
        return {
            "observer": self.status(),
            "active_window": active,
            "active_monitor": screen_info["active_monitor"],
            "monitor_count": screen_info["monitor_count"],
            "primary_resolution": screen_info["primary_resolution"],
            "visual_context": get_visual_context().snapshot(),
            "recent_events": self.get_events(limit=5),
        }

    def _push_event(self, event_type: str, payload: dict[str, Any]) -> None:
        event = {
            "ts": datetime.now(tz=timezone.utc).isoformat(),
            "type": event_type,
            **payload,
        }
        with self._lock:
            self._events.append(event)

    def _handle_foreground_change(self, hwnd: int, title: str, source: str) -> None:
        self._last_hwnd = hwnd
        self._last_title = title
        self._last_activity_ts = time.monotonic()
        get_cache().invalidate_prefix("window:")
        get_cache().invalidate_prefix("ui:")
        info = window_core.get_active_window(refresh=True)
        get_visual_context().sync_active_window(info)
        self._push_event(
            "active_window_changed",
            {
                "hwnd": hwnd,
                "title": title,
                "process_name": info.get("process_name", "unknown"),
                "source": source,
            },
        )

    def _win_event_loop(self) -> None:
        """Native Windows SetWinEventHook message loop for instant foreground-change notifications."""
        self._hook_tid = int(_kernel32.GetCurrentThreadId())

        @_WINEVENTPROC
        def _callback(_hook, event, hwnd, id_obj, _id_child, _tid, _time):
            if self._stop_event.is_set() or not hwnd:
                return
            try:
                if event == _EVENT_SYSTEM_FOREGROUND and id_obj == 0:
                    fg = int(win32gui.GetForegroundWindow() or hwnd)
                    title = win32gui.GetWindowText(fg) if fg else ""
                    if fg != self._last_hwnd or title != self._last_title:
                        self._handle_foreground_change(fg, title, source="win_event_hook")
            except Exception:
                pass

        hook = _user32.SetWinEventHook(
            _EVENT_SYSTEM_FOREGROUND,
            _EVENT_SYSTEM_FOREGROUND,
            0,
            _callback,
            0,
            0,
            _WINEVENT_OUTOFCONTEXT | _WINEVENT_SKIPOWNPROCESS,
        )
        if not hook:
            return

        self._hook_active = True
        msg = wintypes.MSG()
        try:
            while not self._stop_event.is_set():
                res = _user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, _PM_REMOVE)
                if res:
                    if msg.message == _WM_QUIT:
                        break
                    _user32.TranslateMessage(ctypes.byref(msg))
                    _user32.DispatchMessageW(ctypes.byref(msg))
                else:
                    self._stop_event.wait(0.05)
        finally:
            _user32.UnhookWinEvent(hook)
            self._hook_active = False

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._poll_once()
            except Exception:
                pass
            self._stop_event.wait(self._interval_sec)

    def _poll_once(self) -> None:
        # 1. Foreground fallback check (catches title changes within same hwnd)
        hwnd = int(win32gui.GetForegroundWindow() or 0)
        title = win32gui.GetWindowText(hwnd) if hwnd else ""
        if hwnd != self._last_hwnd or title != self._last_title:
            self._handle_foreground_change(hwnd, title, source="poll")

        # 2. Lightweight process launch / exit detection via psutil.pids()
        current_pids = set(psutil.pids())
        launched = current_pids - self._last_pids
        exited = self._last_pids - current_pids
        if launched:
            self._last_activity_ts = time.monotonic()
            names: list[dict[str, Any]] = []
            for pid in list(launched)[:10]:
                try:
                    names.append({"pid": pid, "name": psutil.Process(pid).name()})
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    names.append({"pid": pid, "name": "unknown"})
            self._push_event("processes_launched", {"count": len(launched), "processes": names})
        if exited:
            self._last_activity_ts = time.monotonic()
            self._push_event("processes_exited", {"count": len(exited), "pids": list(exited)[:10]})
        self._last_pids = current_pids

        # 3. Idle-aware screen diff (skip expensive pixel work if idle > 10s unless dhash shifts)
        if self._detect_screen_changes:
            new_hash = screen_core.capture_dhash()
            if self._last_dhash is not None:
                diff_bits = (new_hash ^ self._last_dhash).bit_count()
                if diff_bits >= 4:
                    self._last_activity_ts = time.monotonic()
                    diff_info = screen_core.compute_changed_regions(update_baseline=True)
                    self._push_event(
                        "screen_changed",
                        {
                            "hamming_distance": diff_bits,
                            "changed_pixel_ratio": diff_info.get("changed_pixel_ratio", 0.0),
                            "merged_region": diff_info.get("merged_region"),
                        },
                    )
            self._last_dhash = new_hash


_observer: DesktopObserver | None = None
_observer_lock = threading.Lock()


def get_observer() -> DesktopObserver:
    global _observer
    with _observer_lock:
        if _observer is None:
            _observer = DesktopObserver()
        return _observer
