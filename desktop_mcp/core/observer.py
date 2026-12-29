"""Optional lightweight real-time desktop observation and event tracking service."""

from __future__ import annotations

import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

import psutil
import win32gui

from desktop_mcp.config import get_settings
from desktop_mcp.core import screen as screen_core
from desktop_mcp.core import window as window_core
from desktop_mcp.utils.cache import get_cache


class DesktopObserver:
    """Background service tracking window switches, process launches/exits, and optional screen hash diffs."""

    def __init__(self, max_events: int = 200) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._running = False
        self._interval_sec = get_settings().observation_interval_sec
        self._detect_screen_changes = False
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._last_hwnd: int = 0
        self._last_title: str = ""
        self._last_pids: set[int] = set()
        self._last_dhash: int | None = None
        self._started_at: float | None = None

    @property
    def is_running(self) -> bool:
        return self._running and self._thread is not None and self._thread.is_alive()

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
            self._last_pids = set(psutil.pids())
            self._last_dhash = screen_core.capture_dhash() if detect_screen_changes else None
            self._started_at = time.monotonic()
            self._running = True
            self._thread = threading.Thread(
                target=self._loop,
                name="desktop-mcp-observer",
                daemon=True,
            )
            self._thread.start()
            return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._running = False
            self._stop_event.set()
            thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        with self._lock:
            self._thread = None
            return self.status()

    def status(self) -> dict[str, Any]:
        return {
            "running": self.is_running,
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
        screen_info = screen_core.get_screen_info()
        return {
            "observer": self.status(),
            "active_window": active,
            "active_monitor": screen_info["active_monitor"],
            "monitor_count": screen_info["monitor_count"],
            "primary_resolution": screen_info["primary_resolution"],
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

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._poll_once()
            except Exception:
                pass
            self._stop_event.wait(self._interval_sec)

    def _poll_once(self) -> None:
        # 1. Active window change detection
        hwnd = int(win32gui.GetForegroundWindow() or 0)
        title = win32gui.GetWindowText(hwnd) if hwnd else ""
        if hwnd != self._last_hwnd or title != self._last_title:
            self._last_hwnd = hwnd
            self._last_title = title
            get_cache().invalidate_prefix("window:")
            get_cache().invalidate_prefix("ui:")
            info = window_core.get_active_window(refresh=True)
            self._push_event(
                "active_window_changed",
                {
                    "hwnd": hwnd,
                    "title": title,
                    "process_name": info.get("process_name", "unknown"),
                },
            )

        # 2. Lightweight process launch / exit detection via psutil.pids()
        current_pids = set(psutil.pids())
        launched = current_pids - self._last_pids
        exited = self._last_pids - current_pids
        if launched:
            names: list[dict[str, Any]] = []
            for pid in list(launched)[:10]:
                try:
                    names.append({"pid": pid, "name": psutil.Process(pid).name()})
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    names.append({"pid": pid, "name": "unknown"})
            self._push_event("processes_launched", {"count": len(launched), "processes": names})
        if exited:
            self._push_event("processes_exited", {"count": len(exited), "pids": list(exited)[:10]})
        self._last_pids = current_pids

        # 3. Optional low-cost perceptual screen diff (no full-resolution encoding)
        if self._detect_screen_changes:
            new_hash = screen_core.capture_dhash()
            if self._last_dhash is not None:
                diff_bits = (new_hash ^ self._last_dhash).bit_count()
                if diff_bits >= 4:
                    self._push_event("screen_changed", {"hamming_distance": diff_bits})
            self._last_dhash = new_hash


_observer: DesktopObserver | None = None
_observer_lock = threading.Lock()


def get_observer() -> DesktopObserver:
    global _observer
    with _observer_lock:
        if _observer is None:
            _observer = DesktopObserver()
        return _observer
