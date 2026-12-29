"""High-speed screen observation and screenshot capture using MSS and Pillow."""

from __future__ import annotations

import ctypes
import io
import threading
from typing import Any

import mss
import win32api
import win32gui
from PIL import Image

from desktop_mcp.config import get_settings, set_dpi_awareness
from desktop_mcp.utils.cache import get_cache
from desktop_mcp.utils.performance import now_ns, elapsed_ms
from desktop_mcp.utils.validation import ValidationError, validate_region

set_dpi_awareness()

_thread_local = threading.local()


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


def capture_screen(
    region: dict[str, int] | None = None,
    monitor: int | None = None,
    image_format: str | None = None,
    quality: int | None = None,
    max_width: int | None = None,
    scale: float | None = None,
) -> dict[str, Any]:
    """Capture desktop or region screenshot via MSS and compress with Pillow."""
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

    cap_start = now_ns()
    sct_img = sct.grab(grab_box)
    capture_ms = elapsed_ms(cap_start)

    enc_start = now_ns()
    img = Image.frombuffer("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX", 0, 1)
    orig_w, orig_h = img.size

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

    return {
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
    }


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
