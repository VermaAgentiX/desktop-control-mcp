"""Visual context manager and centralized ROI-to-desktop coordinate mapper."""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class CoordinateTransform:
    """Affine mapping between an image (full or cropped ROI) and desktop pixels."""

    origin_x: int = 0
    origin_y: int = 0
    scale_x: float = 1.0
    scale_y: float = 1.0
    original_width: int = 0
    original_height: int = 0
    image_width: int = 0
    image_height: int = 0

    def to_screen(self, roi_x: float, roi_y: float) -> tuple[int, int]:
        """Convert coordinates inside the captured image back to absolute desktop pixels."""
        sx = int(round(self.origin_x + (float(roi_x) * self.scale_x)))
        sy = int(round(self.origin_y + (float(roi_y) * self.scale_y)))
        return sx, sy

    def to_roi(self, screen_x: float, screen_y: float) -> tuple[int, int, bool]:
        """Convert absolute desktop pixels into image-local coordinates."""
        inv_x = 1.0 / self.scale_x if self.scale_x > 0 else 1.0
        inv_y = 1.0 / self.scale_y if self.scale_y > 0 else 1.0
        rx = int(round((float(screen_x) - self.origin_x) * inv_x))
        ry = int(round((float(screen_y) - self.origin_y) * inv_y))
        in_bounds = (
            (0 <= rx < self.image_width and 0 <= ry < self.image_height)
            if (self.image_width > 0 and self.image_height > 0)
            else True
        )
        return rx, ry, in_bounds

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VisualContextSnapshot:
    """Lightweight state describing the agent's current visual & interaction context."""

    active_hwnd: int = 0
    active_application: str = ""
    active_title: str = ""
    window_bounds: dict[str, int] = field(default_factory=dict)
    canvas_bounds: dict[str, int] = field(default_factory=dict)
    toolbar_bounds: dict[str, int] = field(default_factory=dict)
    interface_regions: dict[str, dict[str, int]] = field(default_factory=dict)
    selected_tool: str = ""
    foreground_color: str = ""
    background_color: str = ""
    last_transform: dict[str, Any] = field(default_factory=dict)
    last_screenshot_meta: dict[str, Any] = field(default_factory=dict)
    last_action: str = ""
    last_action_result: dict[str, Any] = field(default_factory=dict)
    task_progress: list[str] = field(default_factory=list)
    full_screen_captures: int = 0
    roi_captures: int = 0
    skipped_identical_captures: int = 0
    bytes_saved_estimate: int = 0


class VisualContextManager:
    """Thread-safe visual memory, ROI telemetry, and coordinate mapper."""

    def __init__(self, history_size: int = 30) -> None:
        self._lock = threading.RLock()
        self._state = VisualContextSnapshot()
        self._transform = CoordinateTransform()
        self._roi_history: deque[dict[str, Any]] = deque(maxlen=history_size)
        self._tool_stats: dict[str, dict[str, Any]] = {}

    def sync_active_window(self, win_info: dict[str, Any]) -> bool:
        """Update active window info; returns True if foreground window changed."""
        hwnd = int(win_info.get("hwnd") or 0)
        title = str(win_info.get("title") or "")
        proc = str(win_info.get("process_name") or "")
        pos = dict(win_info.get("position") or {})
        dims = dict(win_info.get("dimensions") or {})
        bounds = {
            "left": int(pos.get("left", 0)),
            "top": int(pos.get("top", 0)),
            "right": int(pos.get("right", 0)),
            "bottom": int(pos.get("bottom", 0)),
            "width": int(dims.get("width", max(0, int(pos.get("right", 0)) - int(pos.get("left", 0))))),
            "height": int(dims.get("height", max(0, int(pos.get("bottom", 0)) - int(pos.get("top", 0))))),
        }

        with self._lock:
            changed = (hwnd != self._state.active_hwnd) or (
                bounds != self._state.window_bounds and hwnd != 0
            )
            if hwnd != self._state.active_hwnd:
                # Invalidate app-specific UI regions on window switch
                self._state.canvas_bounds = {}
                self._state.toolbar_bounds = {}
                self._state.interface_regions = {}
                self._state.selected_tool = ""
            self._state.active_hwnd = hwnd
            self._state.active_application = proc
            self._state.active_title = title
            self._state.window_bounds = bounds
            return changed

    def set_interface_regions(
        self,
        hwnd: int,
        toolbar_bounds: dict[str, int] | None = None,
        canvas_bounds: dict[str, int] | None = None,
        regions: dict[str, dict[str, int]] | None = None,
    ) -> None:
        with self._lock:
            if hwnd and self._state.active_hwnd and hwnd != self._state.active_hwnd:
                return
            if toolbar_bounds is not None:
                self._state.toolbar_bounds = dict(toolbar_bounds)
            if canvas_bounds is not None:
                self._state.canvas_bounds = dict(canvas_bounds)
            if regions is not None:
                self._state.interface_regions = {k: dict(v) for k, v in regions.items()}

    def set_tool_state(
        self,
        selected_tool: str | None = None,
        foreground_color: str | None = None,
        background_color: str | None = None,
    ) -> None:
        with self._lock:
            if selected_tool is not None:
                self._state.selected_tool = selected_tool
            if foreground_color is not None:
                self._state.foreground_color = foreground_color
            if background_color is not None:
                self._state.background_color = background_color

    def record_capture(
        self,
        meta: dict[str, Any],
        is_roi: bool,
        full_screen_pixels: int = 1920 * 1080,
    ) -> CoordinateTransform:
        region = meta.get("region") or {}
        orig_w = int(meta.get("original_width") or region.get("width") or 0)
        orig_h = int(meta.get("original_height") or region.get("height") or 0)
        img_w = int(meta.get("width") or orig_w or 1)
        img_h = int(meta.get("height") or orig_h or 1)

        transform = CoordinateTransform(
            origin_x=int(region.get("left", 0)),
            origin_y=int(region.get("top", 0)),
            scale_x=(orig_w / float(img_w)) if img_w > 0 and orig_w > 0 else 1.0,
            scale_y=(orig_h / float(img_h)) if img_h > 0 and orig_h > 0 else 1.0,
            original_width=orig_w,
            original_height=orig_h,
            image_width=img_w,
            image_height=img_h,
        )

        with self._lock:
            self._transform = transform
            self._state.last_transform = transform.to_dict()
            self._state.last_screenshot_meta = {
                "capture_kind": meta.get("capture_kind", "roi" if is_roi else "full_screen"),
                "region": dict(region),
                "width": img_w,
                "height": img_h,
                "original_width": orig_w,
                "original_height": orig_h,
                "bytes_size": int(meta.get("bytes_size", 0)),
                "image_hash": meta.get("image_hash"),
                "unchanged": bool(meta.get("unchanged", False)),
                "ts": datetime.now(tz=timezone.utc).isoformat(),
            }
            if meta.get("unchanged"):
                self._state.skipped_identical_captures += 1
            if is_roi:
                self._state.roi_captures += 1
                roi_px = max(1, orig_w * orig_h)
                if full_screen_pixels > roi_px and meta.get("bytes_size", 0) > 0:
                    ratio = full_screen_pixels / float(roi_px)
                    est_full_bytes = int(meta["bytes_size"] * min(ratio, 20.0))
                    self._state.bytes_saved_estimate += max(0, est_full_bytes - int(meta["bytes_size"]))
            else:
                self._state.full_screen_captures += 1

            self._roi_history.append(
                {
                    "kind": self._state.last_screenshot_meta["capture_kind"],
                    "region": dict(region),
                    "bytes_size": int(meta.get("bytes_size", 0)),
                    "unchanged": bool(meta.get("unchanged", False)),
                }
            )
        return transform

    def record_action(
        self,
        action: str,
        result: dict[str, Any] | None = None,
        progress_note: str | None = None,
    ) -> None:
        with self._lock:
            self._state.last_action = action
            if result is not None:
                # Keep compact copy without binary blobs
                self._state.last_action_result = {
                    k: v for k, v in result.items() if k != "data"
                }
            if progress_note:
                self._state.task_progress.append(progress_note)
                if len(self._state.task_progress) > 50:
                    self._state.task_progress = self._state.task_progress[-50:]

    def map_roi_to_screen(
        self,
        roi_x: float,
        roi_y: float,
        origin_x: int | None = None,
        origin_y: int | None = None,
        scale_x: float | None = None,
        scale_y: float | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            t = self._transform
        eff = CoordinateTransform(
            origin_x=t.origin_x if origin_x is None else int(origin_x),
            origin_y=t.origin_y if origin_y is None else int(origin_y),
            scale_x=t.scale_x if scale_x is None else float(scale_x),
            scale_y=t.scale_y if scale_y is None else float(scale_y),
            original_width=t.original_width,
            original_height=t.original_height,
            image_width=t.image_width,
            image_height=t.image_height,
        )
        sx, sy = eff.to_screen(roi_x, roi_y)
        return {
            "roi_x": roi_x,
            "roi_y": roi_y,
            "screen_x": sx,
            "screen_y": sy,
            "transform": eff.to_dict(),
        }

    def map_screen_to_roi(self, screen_x: float, screen_y: float) -> dict[str, Any]:
        with self._lock:
            t = self._transform
        rx, ry, in_bounds = t.to_roi(screen_x, screen_y)
        return {
            "screen_x": screen_x,
            "screen_y": screen_y,
            "roi_x": rx,
            "roi_y": ry,
            "in_bounds": in_bounds,
            "transform": t.to_dict(),
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            data = asdict(self._state)
            data["roi_history"] = list(self._roi_history)
            total = self._state.full_screen_captures + self._state.roi_captures
            data["roi_usage_ratio"] = (
                round(self._state.roi_captures / float(total), 3) if total > 0 else 0.0
            )
            return data

    def reset(self) -> None:
        with self._lock:
            self._state = VisualContextSnapshot()
            self._transform = CoordinateTransform()
            self._roi_history.clear()


_visual_context: VisualContextManager | None = None
_vc_lock = threading.Lock()


def get_visual_context() -> VisualContextManager:
    """Return global VisualContextManager singleton."""
    global _visual_context
    with _vc_lock:
        if _visual_context is None:
            _visual_context = VisualContextManager()
        return _visual_context
