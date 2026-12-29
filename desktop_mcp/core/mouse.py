"""Low-latency Windows mouse control with high-precision 100ms animated cursor movement."""

from __future__ import annotations

import ctypes
import math
import time
from typing import Any

import win32api

from desktop_mcp.utils.validation import (
    ValidationError,
    get_virtual_screen_bounds,
    validate_coordinates,
    validate_mouse_button,
)

_user32 = ctypes.windll.user32
_winmm = getattr(ctypes.windll, "winmm", None)

_INPUT_MOUSE = 0
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_MIDDLEDOWN = 0x0020
_MOUSEEVENTF_MIDDLEUP = 0x0040
_MOUSEEVENTF_WHEEL = 0x0800
_MOUSEEVENTF_HWHEEL = 0x1000
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_MOUSEEVENTF_ABSOLUTE = 0x8000
_WHEEL_DELTA = 120

DEFAULT_CLICK_MOVE_DURATION = 0.1  # 100ms animated move before clicking


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", ctypes.c_ulong),
        ("u", _INPUT_UNION),
    ]


def _send_mouse_event(flags: int, mouse_data: int = 0) -> None:
    inp = _INPUT(
        type=_INPUT_MOUSE,
        mi=_MOUSEINPUT(
            dx=0,
            dy=0,
            mouseData=ctypes.c_ulong(mouse_data & 0xFFFFFFFF),
            dwFlags=flags,
            time=0,
            dwExtraInfo=None,
        ),
    )
    _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def _button_flags(button: str) -> tuple[int, int]:
    if button == "left":
        return (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP)
    if button == "right":
        return (_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP)
    return (_MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP)


def _send_mouse_move_abs(x: int, y: int) -> None:
    """Move cursor via SendInput MOUSEEVENTF_ABSOLUTE so WinUI3/UWP apps receive real pointer motion."""
    v_left, v_top, v_right, v_bottom = get_virtual_screen_bounds()
    v_w = max(1, v_right - v_left)
    v_h = max(1, v_bottom - v_top)
    abs_x = int(round((x - v_left) * 65535.0 / max(1, v_w - 1)))
    abs_y = int(round((y - v_top) * 65535.0 / max(1, v_h - 1)))
    inp = _INPUT(
        type=_INPUT_MOUSE,
        mi=_MOUSEINPUT(
            dx=abs_x,
            dy=abs_y,
            mouseData=0,
            dwFlags=_MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK,
            time=0,
            dwExtraInfo=None,
        ),
    )
    _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def _move_instant(x: int, y: int) -> None:
    _send_mouse_move_abs(int(x), int(y))


def _move_smooth(x: int, y: int, duration: float) -> None:
    """Animate cursor to (x, y) over exact `duration` seconds using 1ms Windows timer precision."""
    start_x, start_y = win32api.GetCursorPos()
    dx = x - start_x
    dy = y - start_y
    if dx == 0 and dy == 0:
        return

    if _winmm is not None:
        _winmm.timeBeginPeriod(1)
    try:
        frame_dt = 1.0 / 120.0  # ~8.33ms per frame (12 frames per 100ms)
        t_start = time.perf_counter()
        t_end = t_start + duration
        next_frame = t_start + frame_dt

        while True:
            now = time.perf_counter()
            if now >= t_end:
                break
            progress = (now - t_start) / duration
            inv = 1.0 - progress
            eased = 1.0 - (inv * inv * inv)
            nx = int(round(start_x + dx * eased))
            ny = int(round(start_y + dy * eased))
            _send_mouse_move_abs(nx, ny)

            sleep_for = min(next_frame, t_end) - time.perf_counter()
            if sleep_for > 0.0015:
                time.sleep(sleep_for - 0.001)
            while time.perf_counter() < min(next_frame, t_end):
                pass
            next_frame += frame_dt

        _send_mouse_move_abs(int(x), int(y))
    finally:
        if _winmm is not None:
            _winmm.timeEndPeriod(1)


def _move_to(x: int, y: int, duration: float) -> tuple[int, int]:
    vx, vy = validate_coordinates(int(x), int(y))
    if duration < 0 or duration > 10.0:
        raise ValidationError("duration must be between 0 and 10.0 seconds.")
    if duration <= 0.0:
        _move_instant(vx, vy)
    else:
        _move_smooth(vx, vy, float(duration))
    return vx, vy


def get_mouse_position() -> dict[str, int]:
    """Return current cursor (x, y) in physical desktop coordinates."""
    x, y = win32api.GetCursorPos()
    return {"x": int(x), "y": int(y)}


def mouse_move(x: int, y: int, duration: float = DEFAULT_CLICK_MOVE_DURATION) -> dict[str, Any]:
    """Move cursor to absolute screen coordinates (x, y), animated in 100ms by default."""
    vx, vy = _move_to(x, y, duration)
    actual_x, actual_y = win32api.GetCursorPos()
    return {"x": int(actual_x), "y": int(actual_y), "requested": {"x": vx, "y": vy}, "duration": duration}


def mouse_click(
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    clicks: int = 1,
    duration: float = DEFAULT_CLICK_MOVE_DURATION,
) -> dict[str, Any]:
    """Animate cursor to (x, y) in 100ms (default) and click mouse button."""
    btn = validate_mouse_button(button)
    if clicks < 1 or clicks > 5:
        raise ValidationError("clicks must be between 1 and 5.")
    if (x is None) != (y is None):
        raise ValidationError("Both x and y must be provided together, or omit both.")

    if x is not None and y is not None:
        vx, vy = _move_to(x, y, duration)
    else:
        vx, vy = win32api.GetCursorPos()

    down_flag, up_flag = _button_flags(btn)
    for i in range(clicks):
        _send_mouse_event(down_flag)
        _send_mouse_event(up_flag)
        if i + 1 < clicks:
            time.sleep(0.01)

    return {"x": int(vx), "y": int(vy), "button": btn, "clicks": clicks, "duration": duration}


def mouse_double_click(
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    duration: float = DEFAULT_CLICK_MOVE_DURATION,
) -> dict[str, Any]:
    """Animate cursor to (x, y) in 100ms (default) and double-click."""
    return mouse_click(x=x, y=y, button=button, clicks=2, duration=duration)


def mouse_drag(
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
    duration: float = 0.15,
    button: str = "left",
) -> dict[str, Any]:
    """Move to (start_x, start_y) and drag mouse to (end_x, end_y)."""
    btn = validate_mouse_button(button)
    sx, sy = _move_to(start_x, start_y, min(DEFAULT_CLICK_MOVE_DURATION, duration))
    ex, ey = validate_coordinates(int(end_x), int(end_y))
    if duration < 0 or duration > 10.0:
        raise ValidationError("duration must be between 0 and 10.0 seconds.")

    down_flag, up_flag = _button_flags(btn)
    _send_mouse_event(down_flag)
    try:
        if duration > 0.0:
            _move_smooth(ex, ey, float(duration))
        else:
            _move_instant(ex, ey)
    finally:
        _send_mouse_event(up_flag)

    actual_x, actual_y = win32api.GetCursorPos()
    return {
        "start": {"x": sx, "y": sy},
        "end": {"x": int(actual_x), "y": int(actual_y)},
        "button": btn,
        "duration": duration,
        "distance_px": round(math.hypot(ex - sx, ey - sy), 2),
    }


def mouse_scroll(
    amount: int,
    x: int | None = None,
    y: int | None = None,
    direction: str = "vertical",
    duration: float = DEFAULT_CLICK_MOVE_DURATION,
) -> dict[str, Any]:
    """Scroll mouse wheel (animating to x, y in 100ms if coordinates are given)."""
    if amount == 0:
        raise ValidationError("Scroll amount must be non-zero.")
    dir_norm = direction.strip().lower()
    if dir_norm not in ("vertical", "horizontal"):
        raise ValidationError("direction must be 'vertical' or 'horizontal'.")

    if (x is None) != (y is None):
        raise ValidationError("Both x and y must be provided together, or omit both.")
    if x is not None and y is not None:
        vx, vy = _move_to(x, y, duration)
    else:
        vx, vy = win32api.GetCursorPos()

    flag = _MOUSEEVENTF_WHEEL if dir_norm == "vertical" else _MOUSEEVENTF_HWHEEL
    delta = int(amount) * _WHEEL_DELTA
    _send_mouse_event(flag, mouse_data=delta)

    return {"x": int(vx), "y": int(vy), "amount": int(amount), "direction": dir_norm}
