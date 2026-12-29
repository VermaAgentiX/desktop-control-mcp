"""High-speed screen observation, ROI capture, frame diffing, and coordinate-aware encoding."""

from __future__ import annotations

import hashlib
import io
import threading
from typing import Any

import mss
import numpy as np
import win32api
import win32gui
from PIL import Image

from desktop_mcp.config import get_settings, set_dpi_awareness
from desktop_mcp.core.context import get_visual_context
from desktop_mcp.utils.cache import get_cache
from desktop_mcp.utils.performance import elapsed_ms, now_ns
from desktop_mcp.utils.validation import (
    ValidationError,
    get_virtual_screen_bounds,
    validate_region,
)

set_dpi_awareness()

_thread_local = threading.local()
_diff_lock = threading.Lock()
_last_hashes: dict[str, str] = {}
_baseline_rgb: np.ndarray | None = None
_baseline_box: dict[str, int] | None = None


def _get_sct() -> mss.MSS:
    """Return a persistent per-thread MSS instance to eliminate GDI init overhead."""
    sct = getattr(_thread_local, "sct", None)
    if sct is None:
        sct = mss.MSS()
        _thread_local.sct = sct
    return sct


def _compute_screen_info() -> dict[str, Any]:
    sct = _get_sct()
    monitors = list(sct.monitors)
    virtual = monitors[0] if monitors else {"left": 0, "top": 0, "width": 1920, "height": 1080}
    physical_monitors: list[dict[str, Any]] = []
    for idx, mon in enumerate(monitors[1:], start=1):
        physical_monitors.append(
            {
                "index": idx,
                "left": int(mon["left"]),
                "top": int(mon["top"]),
                "width": int(mon["width"]),
                "height": int(mon["height"]),
                "right": int(mon["left"] + mon["width"]),
                "bottom": int(mon["top"] + mon["height"]),
                "is_primary": (mon["left"] == 0 and mon["top"] == 0),
            }
        )
    return {
        "monitor_count": len(physical_monitors),
        "virtual_screen": {
            "left": int(virtual["left"]),
            "top": int(virtual["top"]),
            "width": int(virtual["width"]),
            "height": int(virtual["height"]),
        },
        "monitors": physical_monitors,
    }


def _detect_active_monitor(monitors: list[dict[str, Any]]) -> int:
    """Determine which 1-based monitor holds the foreground window or cursor."""
    if not monitors:
        return 1
    try:
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            cx = (left + right) // 2
            cy = (top + bottom) // 2
        else:
            cx, cy = win32api.GetCursorPos()
    except Exception:
        try:
            cx, cy = win32api.GetCursorPos()
        except Exception:
            return 1

    for mon in monitors:
        if mon["left"] <= cx < mon["right"] and mon["top"] <= cy < mon["bottom"]:
            return int(mon["index"])
    return 1


def get_screen_info(refresh: bool = False) -> dict[str, Any]:
    """Return screen resolution, monitor geometry, monitor count, and active monitor."""
    settings = get_settings()
    cache = get_cache()
    cache_key = "screen:info"
    if refresh:
        cache.invalidate(cache_key)

    base = cache.get_or_set(cache_key, settings.screen_cache_ttl_sec, _compute_screen_info)
    active_idx = _detect_active_monitor(base["monitors"])
    active_mon = next(
        (m for m in base["monitors"] if m["index"] == active_idx),
        base["monitors"][0] if base["monitors"] else None,
    )
    primary_mon = next(
        (m for m in base["monitors"] if m["is_primary"]),
        base["monitors"][0] if base["monitors"] else None,
    )
    return {
        "monitor_count": base["monitor_count"],
        "virtual_screen": base["virtual_screen"],
        "primary_resolution": (
            f"{primary_mon['width']}x{primary_mon['height']}" if primary_mon else "unknown"
        ),
        "active_monitor": active_idx,
        "active_monitor_info": active_mon,
        "monitors": base["monitors"],
    }


def _get_buf() -> io.BytesIO:
    buf = getattr(_thread_local, "buf", None)
    if buf is None:
        buf = io.BytesIO()
        _thread_local.buf = buf
    else:
        buf.seek(0)
        buf.truncate(0)
    return buf


def clamp_box_to_virtual_screen(left: int, top: int, width: int, height: int) -> dict[str, int]:
    """Clamp an arbitrary rectangle to the virtual desktop and ensure non-empty dimensions."""
    v_left, v_top, v_right, v_bottom = get_virtual_screen_bounds()
    r_left = max(v_left, int(left))
    r_top = max(v_top, int(top))
    r_right = min(v_right, int(left) + max(1, int(width)))
    r_bottom = min(v_bottom, int(top) + max(1, int(height)))
    if r_right <= r_left or r_bottom <= r_top:
        raise ValidationError(
            f"Clamped region is empty for ({left}, {top}, {width}x{height}) inside "
            f"[{v_left}, {v_top}, {v_right}, {v_bottom}]."
        )
    return {
        "left": r_left,
        "top": r_top,
        "width": r_right - r_left,
        "height": r_bottom - r_top,
    }


def grab_rgb_array(region: dict[str, int] | None = None, monitor: int = 1) -> tuple[np.ndarray, dict[str, int]]:
    """Grab raw RGB numpy array (H, W, 3) for fast in-memory analysis without encoding overhead."""
    sct = _get_sct()
    if region is not None:
        left, top, width, height = validate_region(
            int(region["left"]), int(region["top"]), int(region["width"]), int(region["height"])
        )
        grab_box = {"left": left, "top": top, "width": width, "height": height}
    else:
        monitors = sct.monitors
        mon_idx = max(0, min(len(monitors) - 1, int(monitor)))
        raw_mon = monitors[mon_idx]
        grab_box = {
            "left": int(raw_mon["left"]),
            "top": int(raw_mon["top"]),
            "width": int(raw_mon["width"]),
            "height": int(raw_mon["height"]),
        }
    sct_img = sct.grab(grab_box)
    # BGRA buffer -> RGB numpy view (zero copy reshape then slice)
    bgra = np.frombuffer(sct_img.bgra, dtype=np.uint8).reshape((sct_img.height, sct_img.width, 4))
    rgb = bgra[:, :, [2, 1, 0]].copy()
    return rgb, grab_box


def capture_screen(
    region: dict[str, int] | None = None,
    monitor: int | None = None,
    image_format: str | None = None,
    quality: int | None = None,
    max_width: int | None = None,
    scale: float | None = None,
    skip_if_unchanged: bool = False,
    capture_kind: str | None = None,
) -> dict[str, Any]:
    """Capture desktop or ROI screenshot via MSS, track transforms, and detect identical frames."""
    settings = get_settings()
    fmt = (image_format or settings.default_image_format).strip().lower()
    if fmt == "jpg":
        fmt = "jpeg"
    if fmt not in ("jpeg", "png"):
        raise ValidationError(f"Unsupported image format '{fmt}'. Use 'jpeg' or 'png'.")

    eff_quality = settings.default_image_quality if quality is None else int(quality)
    if not (1 <= eff_quality <= 95):
        raise ValidationError(f"Image quality must be between 1 and 95, got {eff_quality}.")

    eff_max_width = settings.max_image_width if max_width is None else int(max_width)
    if eff_max_width < 0:
        raise ValidationError("max_width cannot be negative.")

    if scale is not None and not (0.05 <= scale <= 1.0):
        raise ValidationError(f"scale must be between 0.05 and 1.0, got {scale}.")

    sct = _get_sct()
    monitors = sct.monitors

    if region is not None:
        try:
            left = int(region["left"])
            top = int(region["top"])
            width = int(region["width"])
            height = int(region["height"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValidationError(
                "region must be a dict with integer keys: left, top, width, height."
            ) from exc
        left, top, width, height = validate_region(left, top, width, height)
        grab_box = {"left": left, "top": top, "width": width, "height": height}
        target_monitor = None
        is_roi = True
    else:
        mon_idx = 1 if monitor is None else int(monitor)
        if mon_idx < 0 or mon_idx >= len(monitors):
            raise ValidationError(
                f"Invalid monitor index {mon_idx}. Available: 0 (virtual) or 1..{len(monitors) - 1}."
            )
        raw_mon = monitors[mon_idx]
        grab_box = {
            "left": int(raw_mon["left"]),
            "top": int(raw_mon["top"]),
            "width": int(raw_mon["width"]),
            "height": int(raw_mon["height"]),
        }
        target_monitor = mon_idx
        is_roi = False

    cap_start = now_ns()
    sct_img = sct.grab(grab_box)
    capture_ms = elapsed_ms(cap_start)

    # Fast hash on raw pixels (strided contiguous bytes for sub-ms deduplication)
    sampled = np.frombuffer(sct_img.bgra, dtype=np.uint8)[::64].tobytes()
    frame_hash = hashlib.blake2b(sampled, digest_size=16).hexdigest()
    region_key = f"{grab_box['left']},{grab_box['top']},{grab_box['width']},{grab_box['height']}:{fmt}:{eff_max_width}:{scale}"

    with _diff_lock:
        prev_hash = _last_hashes.get(region_key)
        unchanged = prev_hash == frame_hash
        _last_hashes[region_key] = frame_hash

    orig_w, orig_h = sct_img.size
    if skip_if_unchanged and unchanged:
        out_w = orig_w
        out_h = orig_h
        if scale is not None and scale < 1.0:
            out_w = max(1, int(round(orig_w * scale)))
            out_h = max(1, int(round(orig_h * scale)))
        elif eff_max_width > 0 and orig_w > eff_max_width:
            out_w = eff_max_width
            out_h = max(1, int(round(orig_h * (eff_max_width / float(orig_w)))))

        payload: dict[str, Any] = {
            "data": b"",
            "format": fmt,
            "mime_type": f"image/{fmt}",
            "width": out_w,
            "height": out_h,
            "original_width": orig_w,
            "original_height": orig_h,
            "bytes_size": 0,
            "capture_ms": capture_ms,
            "encode_ms": 0.0,
            "monitor": target_monitor,
            "region": grab_box,
            "image_hash": frame_hash,
            "unchanged": True,
            "capture_kind": capture_kind or ("roi" if is_roi else "full_screen"),
        }
        transform = get_visual_context().record_capture(payload, is_roi=is_roi)
        payload["coordinate_transform"] = transform.to_dict()
        return payload

    enc_start = now_ns()
    img = Image.frombuffer("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX", 0, 1)

    if scale is not None and scale < 1.0:
        new_w = max(1, int(round(orig_w * scale)))
        new_h = max(1, int(round(orig_h * scale)))
        img = img.resize((new_w, new_h), Image.Resampling.BILINEAR)
    elif eff_max_width > 0 and orig_w > eff_max_width:
        ratio = eff_max_width / float(orig_w)
        new_h = max(1, int(round(orig_h * ratio)))
        img = img.resize((eff_max_width, new_h), Image.Resampling.BILINEAR)

    buf = _get_buf()
    if fmt == "jpeg":
        img.save(buf, format="JPEG", quality=eff_quality, optimize=False, subsampling=2)
        mime_type = "image/jpeg"
    else:
        img.save(buf, format="PNG", compress_level=1, optimize=False)
        mime_type = "image/png"
    raw_bytes = buf.getvalue()
    encode_ms = elapsed_ms(enc_start)

    payload = {
        "data": raw_bytes,
        "format": fmt,
        "mime_type": mime_type,
        "width": img.width,
        "height": img.height,
        "original_width": orig_w,
        "original_height": orig_h,
        "bytes_size": len(raw_bytes),
        "capture_ms": capture_ms,
        "encode_ms": encode_ms,
        "monitor": target_monitor,
        "region": grab_box,
        "image_hash": frame_hash,
        "unchanged": unchanged,
        "capture_kind": capture_kind or ("roi" if is_roi else "full_screen"),
    }
    transform = get_visual_context().record_capture(payload, is_roi=is_roi)
    payload["coordinate_transform"] = transform.to_dict()
    return payload


def capture_screen_region(
    x: int,
    y: int,
    width: int,
    height: int,
    image_format: str | None = None,
    quality: int | None = None,
    max_width: int | None = None,
    scale: float | None = None,
    skip_if_unchanged: bool = False,
) -> dict[str, Any]:
    """Capture an exact desktop region (x, y, width, height) with coordinate mapping metadata."""
    box = clamp_box_to_virtual_screen(x, y, width, height)
    # Default max_width=0 for targeted ROIs unless explicitly given so ROI coordinates stay 1:1
    eff_max_w = 0 if max_width is None else max_width
    return capture_screen(
        region=box,
        image_format=image_format,
        quality=quality,
        max_width=eff_max_w,
        scale=scale,
        skip_if_unchanged=skip_if_unchanged,
        capture_kind="roi_region",
    )


def capture_region_around(
    x: int,
    y: int,
    radius: int = 150,
    image_format: str | None = None,
    quality: int | None = None,
    max_width: int | None = None,
    skip_if_unchanged: bool = False,
) -> dict[str, Any]:
    """Capture a square ROI centered around desktop coordinate (x, y) clamped to screen bounds."""
    if radius <= 0 or radius > 2000:
        raise ValidationError(f"radius must be between 1 and 2000, got {radius}.")
    box = clamp_box_to_virtual_screen(int(x) - int(radius), int(y) - int(radius), int(radius) * 2, int(radius) * 2)
    eff_max_w = 0 if max_width is None else max_width
    res = capture_screen(
        region=box,
        image_format=image_format,
        quality=quality,
        max_width=eff_max_w,
        skip_if_unchanged=skip_if_unchanged,
        capture_kind="roi_around_point",
    )
    res["center"] = {"x": int(x), "y": int(y), "radius": int(radius)}
    return res


def capture_active_window(
    padding: int = 0,
    image_format: str | None = None,
    quality: int | None = None,
    max_width: int | None = None,
    skip_if_unchanged: bool = False,
) -> dict[str, Any]:
    """Capture only the active foreground window rectangle."""
    from desktop_mcp.core import window as win_core

    win = win_core.get_active_window(refresh=True)
    hwnd = int(win.get("hwnd") or 0)
    if not hwnd:
        raise LookupError("No active foreground window found.")
    get_visual_context().sync_active_window(win)
    pos = win["position"]
    dims = win["dimensions"]
    box = clamp_box_to_virtual_screen(
        pos["left"] - int(padding),
        pos["top"] - int(padding),
        dims["width"] + 2 * int(padding),
        dims["height"] + 2 * int(padding),
    )
    res = capture_screen(
        region=box,
        image_format=image_format,
        quality=quality,
        max_width=max_width,
        skip_if_unchanged=skip_if_unchanged,
        capture_kind="active_window",
    )
    res["window"] = {"hwnd": hwnd, "title": win.get("title", ""), "process_name": win.get("process_name", "")}
    return res


def capture_element(
    element_id: str,
    padding: int = 4,
    image_format: str | None = None,
    quality: int | None = None,
    skip_if_unchanged: bool = False,
) -> dict[str, Any]:
    """Capture a tight ROI around a cached UI Automation element."""
    from desktop_mcp.core.ui_inspector import get_ui_engine

    meta = get_ui_engine().read_ui_element_sync(element_id)
    rect = meta.get("rect") or {}
    if int(rect.get("width", 0)) <= 0 or int(rect.get("height", 0)) <= 0:
        raise ValidationError(f"Element '{element_id}' has empty bounding rectangle.")
    box = clamp_box_to_virtual_screen(
        int(rect["left"]) - int(padding),
        int(rect["top"]) - int(padding),
        int(rect["width"]) + 2 * int(padding),
        int(rect["height"]) + 2 * int(padding),
    )
    res = capture_screen(
        region=box,
        image_format=image_format,
        quality=quality,
        max_width=0,
        skip_if_unchanged=skip_if_unchanged,
        capture_kind="ui_element",
    )
    res["element"] = {
        "element_id": element_id,
        "name": meta.get("name", ""),
        "control_type": meta.get("control_type", ""),
    }
    return res


def capture_toolbar_region(
    hwnd: int | None = None,
    refresh: bool = False,
    image_format: str | None = None,
    quality: int | None = None,
) -> dict[str, Any]:
    """Detect and capture only the active window's toolbar/ribbon strip."""
    from desktop_mcp.core.perception import detect_interface_regions

    regions = detect_interface_regions(hwnd=hwnd, refresh=refresh)
    tb = regions.get("toolbar")
    if not tb:
        raise LookupError("Could not determine toolbar region for target window.")
    box = clamp_box_to_virtual_screen(tb["left"], tb["top"], tb["width"], tb["height"])
    res = capture_screen(
        region=box,
        image_format=image_format,
        quality=quality,
        max_width=0,
        capture_kind="toolbar_region",
    )
    res["detected_region"] = tb
    return res


def capture_canvas_region(
    hwnd: int | None = None,
    refresh: bool = False,
    image_format: str | None = None,
    quality: int | None = None,
    max_width: int | None = None,
) -> dict[str, Any]:
    """Detect and capture only the active application's canvas/workspace region."""
    from desktop_mcp.core.perception import detect_interface_regions

    regions = detect_interface_regions(hwnd=hwnd, refresh=refresh)
    cv = regions.get("canvas")
    if not cv:
        raise LookupError("Could not determine canvas region for target window.")
    box = clamp_box_to_virtual_screen(cv["left"], cv["top"], cv["width"], cv["height"])
    eff_max_w = 0 if max_width is None else max_width
    res = capture_screen(
        region=box,
        image_format=image_format,
        quality=quality,
        max_width=eff_max_w,
        capture_kind="canvas_region",
    )
    res["detected_region"] = cv
    return res


def compute_changed_regions(
    monitor: int = 1,
    block_size: int = 16,
    threshold: int = 14,
    min_area: int = 64,
    update_baseline: bool = True,
) -> dict[str, Any]:
    """Compare current screen frame against previous baseline using fast block-level numpy diff."""
    global _baseline_rgb, _baseline_box
    rgb, box = grab_rgb_array(monitor=monitor)
    with _diff_lock:
        prev = _baseline_rgb
        prev_box = _baseline_box
        if update_baseline or prev is None or prev_box != box:
            _baseline_rgb = rgb
            _baseline_box = box

    if prev is None or prev_box != box or prev.shape != rgb.shape:
        return {
            "baseline_initialized": True,
            "has_changes": True,
            "changed_pixel_ratio": 1.0,
            "changed_boxes": [box],
            "merged_region": box,
            "monitor_box": box,
        }

    # Fast absolute difference on downsampled blocks for sub-5ms change detection
    diff = np.abs(rgb.astype(np.int16) - prev.astype(np.int16)).max(axis=2)
    changed_mask = diff > threshold
    changed_ratio = float(changed_mask.mean())
    if changed_ratio == 0.0:
        return {
            "baseline_initialized": False,
            "has_changes": False,
            "changed_pixel_ratio": 0.0,
            "changed_boxes": [],
            "merged_region": None,
            "monitor_box": box,
        }

    h, w = changed_mask.shape
    bh = max(1, h // block_size)
    bw = max(1, w // block_size)
    cropped = changed_mask[: bh * block_size, : bw * block_size]
    grid = cropped.reshape(bh, block_size, bw, block_size).any(axis=(1, 3))
    ys, xs = np.where(grid)
    if len(ys) == 0:
        return {
            "baseline_initialized": False,
            "has_changes": False,
            "changed_pixel_ratio": round(changed_ratio, 6),
            "changed_boxes": [],
            "merged_region": None,
            "monitor_box": box,
        }

    # Connected-component clustering on the tiny (bh x bw) boolean grid
    visited = np.zeros_like(grid, dtype=bool)
    boxes: list[dict[str, int]] = []
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if visited[sy, sx]:
            continue
        stack = [(sy, sx)]
        visited[sy, sx] = True
        min_y = max_y = sy
        min_x = max_x = sx
        while stack:
            cy, cx = stack.pop()
            if cy < min_y:
                min_y = cy
            if cy > max_y:
                max_y = cy
            if cx < min_x:
                min_x = cx
            if cx > max_x:
                max_x = cx
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < bh and 0 <= nx < bw and grid[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        stack.append((ny, nx))
        rx = box["left"] + min_x * block_size
        ry = box["top"] + min_y * block_size
        rw = (max_x - min_x + 1) * block_size
        rh = (max_y - min_y + 1) * block_size
        if rw * rh >= min_area:
            clamped = clamp_box_to_virtual_screen(rx, ry, rw, rh)
            boxes.append(clamped)

    if not boxes:
        return {
            "baseline_initialized": False,
            "has_changes": False,
            "changed_pixel_ratio": round(changed_ratio, 6),
            "changed_boxes": [],
            "merged_region": None,
            "monitor_box": box,
        }

    m_left = min(b["left"] for b in boxes)
    m_top = min(b["top"] for b in boxes)
    m_right = max(b["left"] + b["width"] for b in boxes)
    m_bottom = max(b["top"] + b["height"] for b in boxes)
    merged = clamp_box_to_virtual_screen(m_left, m_top, m_right - m_left, m_bottom - m_top)
    return {
        "baseline_initialized": False,
        "has_changes": True,
        "changed_pixel_ratio": round(changed_ratio, 6),
        "changed_boxes": boxes[:20],
        "merged_region": merged,
        "monitor_box": box,
    }


def capture_changed_regions(
    monitor: int = 1,
    padding: int = 16,
    min_area: int = 64,
    image_format: str | None = None,
    quality: int | None = None,
) -> dict[str, Any]:
    """Detect screen changes since last capture and return ONLY the tight changed ROI."""
    diff_info = compute_changed_regions(monitor=monitor, min_area=min_area, update_baseline=True)
    merged = diff_info.get("merged_region")
    if not diff_info["has_changes"] or not merged:
        return {
            "data": b"",
            "format": image_format or get_settings().default_image_format,
            "mime_type": "image/jpeg",
            "width": 0,
            "height": 0,
            "original_width": 0,
            "original_height": 0,
            "bytes_size": 0,
            "capture_ms": 0.0,
            "encode_ms": 0.0,
            "monitor": monitor,
            "region": diff_info["monitor_box"],
            "unchanged": True,
            "has_changes": False,
            "changed_boxes": [],
            "changed_pixel_ratio": 0.0,
            "capture_kind": "changed_region",
        }

    padded = clamp_box_to_virtual_screen(
        merged["left"] - int(padding),
        merged["top"] - int(padding),
        merged["width"] + 2 * int(padding),
        merged["height"] + 2 * int(padding),
    )
    res = capture_screen(
        region=padded,
        image_format=image_format,
        quality=quality,
        max_width=0,
        capture_kind="changed_region",
    )
    res["has_changes"] = True
    res["baseline_initialized"] = diff_info["baseline_initialized"]
    res["changed_boxes"] = diff_info["changed_boxes"]
    res["changed_pixel_ratio"] = diff_info["changed_pixel_ratio"]
    return res


def reset_change_baseline() -> None:
    """Clear stored baseline frame and frame-hash cache (useful for tests)."""
    global _baseline_rgb, _baseline_box
    with _diff_lock:
        _baseline_rgb = None
        _baseline_box = None
        _last_hashes.clear()


def capture_dhash(grid_size: int = 8) -> int:
    """Fast 64-bit difference hash of the primary screen for lightweight change detection."""
    sct = _get_sct()
    mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
    sct_img = sct.grab(mon)
    img = Image.frombytes("RGB", sct_img.size, sct_img.rgb).convert("L")
    small = img.resize((grid_size + 1, grid_size), Image.Resampling.BILINEAR)
    pixels = list(small.getdata())
    bits = 0
    row_stride = grid_size + 1
    for y in range(grid_size):
        row_off = y * row_stride
        for x in range(grid_size):
            if pixels[row_off + x] > pixels[row_off + x + 1]:
                bits |= 1 << (y * grid_size + x)
    return bits
