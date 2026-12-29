"""Low-latency Windows keyboard input using native SendInput and Win32 virtual keys."""

from __future__ import annotations

import ctypes
import time
from typing import Any, Iterable

from desktop_mcp.utils.validation import ValidationError, normalize_hotkey, normalize_key

_user32 = ctypes.windll.user32

_INPUT_KEYBOARD = 1
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_MAPVK_VK_TO_VSC = 0

_VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "alt": 0x12,
    "pause": 0x13,
    "capslock": 0x14,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "delete": 0x2E,
    "win": 0x5B,
    "winleft": 0x5B,
    "winright": 0x5C,
    "apps": 0x5D,
    "num0": 0x60,
    "num1": 0x61,
    "num2": 0x62,
    "num3": 0x63,
    "num4": 0x64,
    "num5": 0x65,
    "num6": 0x66,
    "num7": 0x67,
    "num8": 0x68,
    "num9": 0x69,
    "multiply": 0x6A,
    "add": 0x6B,
    "subtract": 0x6D,
    "decimal": 0x6E,
    "divide": 0x6F,
    "numlock": 0x90,
    "scrolllock": 0x91,
    "shiftleft": 0xA0,
    "shiftright": 0xA1,
    "ctrlleft": 0xA2,
    "ctrlright": 0xA3,
    "altleft": 0xA4,
    "altright": 0xA5,
    "browserback": 0xA6,
    "browserforward": 0xA7,
    "browserrefresh": 0xA8,
    "volumemute": 0xAD,
    "volumedown": 0xAE,
    "volumeup": 0xAF,
    "nexttrack": 0xB0,
    "prevtrack": 0xB1,
    "stop": 0xB2,
    "playpause": 0xB3,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
}

_EXTENDED_VKS: frozenset[int] = frozenset(
    {
        0x21,
        0x22,
        0x23,
        0x24,
        0x25,
        0x26,
        0x27,
        0x28,
        0x2C,
        0x2D,
        0x2E,
        0x5B,
        0x5C,
        0x5D,
        0xA3,
        0xA5,
        0x6F,
    }
)

_ALL_MODIFIER_VKS: tuple[int, ...] = (
    0x10,
    0x11,
    0x12,
    0xA0,
    0xA1,
    0xA2,
    0xA3,
    0xA4,
    0xA5,
    0x5B,
    0x5C,
)


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", ctypes.c_ulong),
        ("u", _INPUT_UNION),
    ]


def _send_inputs(inputs: list[_INPUT]) -> int:
    if not inputs:
        return 0
    arr = (_INPUT * len(inputs))(*inputs)
    sent = int(_user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT)))
    if sent == 0:
        err = ctypes.GetLastError()
        raise OSError(err, f"Win32 SendInput failed (sent 0/{len(inputs)} events, GetLastError={err}).")
    return sent


def _resolve_vk(norm_key: str) -> int | None:
    if norm_key in _VK_MAP:
        return _VK_MAP[norm_key]
    if len(norm_key) == 1:
        vk_scan = _user32.VkKeyScanW(ord(norm_key))
        if vk_scan != -1:
            return vk_scan & 0xFF
    return None


def _vk_input(vk: int, key_up: bool = False) -> _INPUT:
    flags = _KEYEVENTF_KEYUP if key_up else 0
    if vk in _EXTENDED_VKS:
        flags |= _KEYEVENTF_EXTENDEDKEY
    scan = _user32.MapVirtualKeyW(vk, _MAPVK_VK_TO_VSC)
    return _INPUT(
        type=_INPUT_KEYBOARD,
        ki=_KEYBDINPUT(
            wVk=vk,
            wScan=scan,
            dwFlags=flags,
            time=0,
            dwExtraInfo=None,
        ),
    )


def _unicode_inputs_for_char(ch: str) -> list[_INPUT]:
    # Encode to UTF-16LE to support BMP and surrogate pairs cleanly
    encoded = ch.encode("utf-16-le")
    events: list[_INPUT] = []
    for i in range(0, len(encoded), 2):
        code_unit = int.from_bytes(encoded[i : i + 2], "little")
        events.append(
            _INPUT(
                type=_INPUT_KEYBOARD,
                ki=_KEYBDINPUT(
                    wVk=0,
                    wScan=code_unit,
                    dwFlags=_KEYEVENTF_UNICODE,
                    time=0,
                    dwExtraInfo=None,
                ),
            )
        )
        events.append(
            _INPUT(
                type=_INPUT_KEYBOARD,
                ki=_KEYBDINPUT(
                    wVk=0,
                    wScan=code_unit,
                    dwFlags=_KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP,
                    time=0,
                    dwExtraInfo=None,
                ),
            )
        )
    return events


def _char_inputs(ch: str) -> list[_INPUT]:
    """Generate native Win32 VK+scan events for mapped characters, falling back to Unicode."""
    if ch == "\n":
        return [_vk_input(0x0D, False), _vk_input(0x0D, True)]
    if ch == "\t":
        return [_vk_input(0x09, False), _vk_input(0x09, True)]

    vk_scan = _user32.VkKeyScanW(ord(ch))
    if vk_scan != -1:
        vk = vk_scan & 0xFF
        shift_state = (vk_scan >> 8) & 0xFF
        # Only use VK path when no unexpected Ctrl/Alt chord is required (plain or Shift)
        if shift_state in (0, 1):
            events: list[_INPUT] = []
            need_shift = shift_state == 1
            if need_shift:
                events.append(_vk_input(0x10, False))  # VK_SHIFT down
            events.append(_vk_input(vk, False))
            events.append(_vk_input(vk, True))
            if need_shift:
                events.append(_vk_input(0x10, True))  # VK_SHIFT up
            return events

    return _unicode_inputs_for_char(ch)


def keyboard_write(text: str, interval: float = 0.0) -> dict[str, Any]:
    """Type text at maximum speed using Win32 VK+ScanCode (and Unicode fallback)."""
    if not isinstance(text, str):
        raise ValidationError("text must be a string.")
    if interval < 0 or interval > 1.0:
        raise ValidationError("interval must be between 0 and 1.0 seconds.")
    if not text:
        return {"characters": 0, "interval": interval}

    if interval == 0.0:
        batch: list[_INPUT] = []
        for ch in text:
            batch.extend(_char_inputs(ch))
            if len(batch) >= 256:
                _send_inputs(batch)
                batch.clear()
        if batch:
            _send_inputs(batch)
    else:
        for idx, ch in enumerate(text):
            _send_inputs(_char_inputs(ch))
            if idx + 1 < len(text):
                time.sleep(interval)

    return {"characters": len(text), "interval": interval}


def keyboard_type(text: str, interval: float = 0.0) -> dict[str, Any]:
    """Type text string without artificial delays (alias to high-speed Unicode typing)."""
    return keyboard_write(text=text, interval=interval)


def keyboard_press(key: str, presses: int = 1, interval: float = 0.0) -> dict[str, Any]:
    """Press and release a single validated key (supports special keys like enter, f5, tab)."""
    norm = normalize_key(key)
    if presses < 1 or presses > 50:
        raise ValidationError("presses must be between 1 and 50.")
    if interval < 0 or interval > 1.0:
        raise ValidationError("interval must be between 0 and 1.0 seconds.")

    vk = _resolve_vk(norm)
    if vk is None:
        raise ValidationError(f"Cannot map key '{key}' to a Windows virtual key code.")
    for i in range(presses):
        _send_inputs([_vk_input(vk, False), _vk_input(vk, True)])
        if i + 1 < presses and interval > 0:
            time.sleep(interval)

    return {"key": norm, "presses": presses}


def keyboard_hotkey(keys: str | Iterable[str]) -> dict[str, Any]:
    """Execute a validated key combination such as ['ctrl', 'c'] or 'ctrl+shift+s'."""
    norm_keys = normalize_hotkey(keys)
    vks: list[int] = []
    for k in norm_keys:
        vk = _resolve_vk(k)
        if vk is None:
            raise ValidationError(f"Cannot map hotkey key '{k}' to a Windows virtual key code.")
        vks.append(vk)

    pressed: list[int] = []
    try:
        down_batch = []
        for vk in vks:
            down_batch.append(_vk_input(vk, False))
            pressed.append(vk)
        _send_inputs(down_batch)
    finally:
        up_batch = [_vk_input(vk, True) for vk in reversed(pressed)]
        _send_inputs(up_batch)

    return {"keys": norm_keys, "backend": "win32_sendinput"}


def keyboard_release_all() -> dict[str, Any]:
    """Release all common modifier keys (Ctrl, Shift, Alt, Win) to recover from stuck states."""
    up_batch = [_vk_input(vk, True) for vk in _ALL_MODIFIER_VKS]
    _send_inputs(up_batch)
    return {"released_modifiers": len(_ALL_MODIFIER_VKS)}
