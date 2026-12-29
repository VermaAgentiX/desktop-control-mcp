"""Input, coordinate, path, key, and command validation utilities."""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path
from typing import Iterable, Tuple

from desktop_mcp.config import get_settings

# Canonical Windows / PyAutoGUI key aliases mapped to normalized key names
KEY_ALIASES: dict[str, str] = {
    "control": "ctrl",
    "lcontrol": "ctrlleft",
    "rcontrol": "ctrlright",
    "lctrl": "ctrlleft",
    "rctrl": "ctrlright",
    "return": "enter",
    "esc": "escape",
    "del": "delete",
    "ins": "insert",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "windows": "win",
    "super": "win",
    "cmd": "win",
    "lwin": "winleft",
    "rwin": "winright",
    "lalt": "altleft",
    "ralt": "altright",
    "lshift": "shiftleft",
    "rshift": "shiftright",
    "prtsc": "printscreen",
    "prtscr": "printscreen",
    "caps": "capslock",
    "spacebar": "space",
    " ": "space",
}

VALID_NAMED_KEYS: frozenset[str] = frozenset(
    {
        "enter",
        "tab",
        "space",
        "backspace",
        "delete",
        "insert",
        "home",
        "end",
        "pageup",
        "pagedown",
        "escape",
        "up",
        "down",
        "left",
        "right",
        "ctrl",
        "ctrlleft",
        "ctrlright",
        "alt",
        "altleft",
        "altright",
        "shift",
        "shiftleft",
        "shiftright",
        "win",
        "winleft",
        "winright",
        "capslock",
        "numlock",
        "scrolllock",
        "printscreen",
        "pause",
        "apps",
        "volumeup",
        "volumedown",
        "volumemute",
        "playpause",
        "nexttrack",
        "prevtrack",
        "stop",
        "browserback",
        "browserforward",
        "browserrefresh",
        *(f"f{i}" for i in range(1, 25)),
        *(f"num{i}" for i in range(10)),
        "add",
        "subtract",
        "multiply",
        "divide",
        "decimal",
    }
)

VALID_MOUSE_BUTTONS: frozenset[str] = frozenset({"left", "right", "middle"})

# Always blocked: security controls, antivirus, UAC, disk wiping, shadow copy destruction
HARD_BLOCKED_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bset-mppreference\b", re.IGNORECASE),
    re.compile(r"\badd-mppreference\b", re.IGNORECASE),
    re.compile(r"\bdisablerealtimemonitoring\b", re.IGNORECASE),
    re.compile(r"\bwindefend\b", re.IGNORECASE),
    re.compile(r"\benablelua\b", re.IGNORECASE),
    re.compile(r"\bnetsh\s+advfirewall\s+set\b.*\bstate\s+off\b", re.IGNORECASE),
    re.compile(r"\bformat(\.com|\.exe)?\s+[a-z]:", re.IGNORECASE),
    re.compile(r"\bdiskpart\b", re.IGNORECASE),
    re.compile(r"\bbcdedit\b", re.IGNORECASE),
    re.compile(r"\bvssadmin\s+delete\b", re.IGNORECASE),
    re.compile(r"\bcipher\s+/w\b", re.IGNORECASE),
    re.compile(r"\brm\s+-rf\s+[/\\](\s|$)", re.IGNORECASE),
    re.compile(r"\bremove-item\b.*(\s[a-z]:\\(\s|$|\*)|\s/(\s|$|\*))", re.IGNORECASE),
)

# Destructive / privileged patterns requiring explicit confirmation
DESTRUCTIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(remove-item|del|erase|rmdir|rd|rm)\b", re.IGNORECASE),
    re.compile(r"\b(stop-process|taskkill|kill)\b", re.IGNORECASE),
    re.compile(r"\b(stop-service|restart-service|sc\s+(stop|delete|config))\b", re.IGNORECASE),
    re.compile(r"\b(shutdown|restart-computer|stop-computer|logoff)\b", re.IGNORECASE),
    re.compile(r"\breg\s+(add|delete|import)\b", re.IGNORECASE),
    re.compile(r"\b(net\s+user|net\s+localgroup|takeown|icacls\s+.*\s*/(grant|deny|remove|setowner))\b", re.IGNORECASE),
    re.compile(r"\b(move-item|rename-item|set-content|clear-content)\b", re.IGNORECASE),
    re.compile(r"\b(git\s+(reset\s+--hard|clean\s+-fd|push\s+--force))\b", re.IGNORECASE),
)

CRITICAL_PROTECTED_PROCESSES: frozenset[str] = frozenset(
    {
        "system",
        "system idle process",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "lsass.exe",
        "svchost.exe",
        "winlogon.exe",
        "dwm.exe",
        "fontdrvhost.exe",
        "explorer.exe",
        "sihost.exe",
        "taskhostw.exe",
        "ctfmon.exe",
        "msmpeng.exe",
        "securityhealthservice.exe",
    }
)


class ValidationError(ValueError):
    """Raised when user or agent input fails validation."""


class PermissionDeniedError(PermissionError):
    """Raised when a path or command violates security policy."""


class ApprovalRequiredError(PermissionError):
    """Raised when a destructive or privileged action lacks explicit confirmation."""


def get_virtual_screen_bounds() -> Tuple[int, int, int, int]:
    """Return (left, top, right, bottom) of the virtual desktop in physical pixels."""
    if os.name == "nt":
        import ctypes

        user32 = ctypes.windll.user32
        left = int(user32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
        top = int(user32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
        width = int(user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
        height = int(user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
        if width > 0 and height > 0:
            return (left, top, left + width, top + height)
    return (0, 0, 1920, 1080)


def validate_coordinates(x: int, y: int) -> Tuple[int, int]:
    """Validate that (x, y) lies within the virtual desktop bounds."""
    left, top, right, bottom = get_virtual_screen_bounds()
    if not (left <= x < right and top <= y < bottom):
        raise ValidationError(
            f"Coordinates ({x}, {y}) are outside virtual screen bounds "
            f"[{left}, {top}, {right - 1}, {bottom - 1}]."
        )
    return int(x), int(y)


def validate_region(left: int, top: int, width: int, height: int) -> Tuple[int, int, int, int]:
    """Validate screenshot capture region lies within the virtual desktop."""
    if width <= 0 or height <= 0:
        raise ValidationError(f"Region width and height must be positive, got {width}x{height}.")
    v_left, v_top, v_right, v_bottom = get_virtual_screen_bounds()
    if left < v_left or top < v_top or (left + width) > v_right or (top + height) > v_bottom:
        raise ValidationError(
            f"Region ({left}, {top}, {width}x{height}) exceeds virtual screen bounds "
            f"[{v_left}, {v_top}, {v_right}, {v_bottom}]."
        )
    return int(left), int(top), int(width), int(height)


def validate_mouse_button(button: str) -> str:
    norm = button.strip().lower()
    if norm not in VALID_MOUSE_BUTTONS:
        raise ValidationError(
            f"Invalid mouse button '{button}'. Expected one of {sorted(VALID_MOUSE_BUTTONS)}."
        )
    return norm


def normalize_key(key: str) -> str:
    """Validate and normalize a keyboard key name."""
    if not isinstance(key, str) or not key:
        raise ValidationError("Key must be a non-empty string.")
    lowered = key.lower().strip()
    if key == " ":
        return "space"
    mapped = KEY_ALIASES.get(lowered, lowered)
    if mapped in VALID_NAMED_KEYS:
        return mapped
    if len(key) == 1 and key.isprintable():
        return key.lower()
    raise ValidationError(f"Unsupported or invalid key name: '{key}'.")


def normalize_hotkey(keys: str | Iterable[str]) -> list[str]:
    """Normalize either ['ctrl', 'c'] or 'ctrl+c' into validated key names."""
    if isinstance(keys, str):
        raw = [part.strip() for part in keys.split("+") if part.strip()]
    else:
        raw = [str(k).strip() for k in keys if str(k).strip()]
    if not raw:
        raise ValidationError("Hotkey sequence cannot be empty.")
    return [normalize_key(k) for k in raw]


def validate_path(path: str | Path, must_exist: bool = False) -> Path:
    """Resolve path and verify it falls inside configured permitted directories."""
    if not path or not str(path).strip():
        raise ValidationError("Path cannot be empty.")
    settings = get_settings()
    target = Path(path).expanduser().resolve()
    permitted = settings.resolved_permitted_paths()

    allowed = False
    for base in permitted:
        try:
            if target.is_relative_to(base):
                allowed = True
                break
        except ValueError:
            continue

    if not allowed:
        raise PermissionDeniedError(
            f"Access denied: '{target}' is outside permitted directories ({[str(p) for p in permitted]})."
        )

    if must_exist and not target.exists():
        raise FileNotFoundError(f"Path does not exist: '{target}'.")
    return target


def is_permitted_root(path: Path) -> bool:
    """Return True if path itself is one of the permitted root directories or a drive root."""
    resolved = path.resolve()
    if resolved == resolved.parent:
        return True
    for base in get_settings().resolved_permitted_paths():
        if resolved == base:
            return True
    return False


def _split_unquoted_segments(command: str) -> list[str]:
    """Split command on ;, &&, ||, | only outside single or double quotes."""
    segments: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
        elif ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
        elif ch == "`" and not in_single and i + 1 < n:
            buf.append(command[i : i + 2])
            i += 2
        elif not in_single and not in_double:
            if command.startswith("&&", i) or command.startswith("||", i):
                segments.append("".join(buf))
                buf.clear()
                i += 2
            elif ch in (";", "|"):
                segments.append("".join(buf))
                buf.clear()
                i += 1
            else:
                buf.append(ch)
                i += 1
        else:
            buf.append(ch)
            i += 1
    if buf:
        segments.append("".join(buf))
    return segments


def _extract_command_segments(command: str) -> list[str]:
    """Split chained/piped commands into base command tokens."""
    segments = _split_unquoted_segments(command)
    heads: list[str] = []
    for seg in segments:
        stripped = seg.strip()
        if not stripped:
            continue
        try:
            tokens = shlex.split(stripped, posix=False)
        except ValueError:
            tokens = stripped.split()
        if not tokens:
            continue
        head = tokens[0].strip("\"'")
        head_name = Path(head).name.lower()
        if head_name.endswith(".exe"):
            head_name = head_name[:-4]
        heads.append(head_name)
    return heads


def validate_command(
    command: str,
    confirm_destructive: bool = False,
) -> None:
    """Enforce hard security blocks, destructive confirmation, and allowlist."""
    if not command or not command.strip():
        raise ValidationError("Command cannot be empty.")

    settings = get_settings()
    if not settings.enable_command_tools:
        raise PermissionDeniedError("Command execution tools are disabled by configuration.")

    for pattern in HARD_BLOCKED_PATTERNS:
        if pattern.search(command):
            raise PermissionDeniedError(
                "Command blocked: security-control modification, antivirus tampering, or system-wipe commands are prohibited."
            )

    is_destructive = any(pattern.search(command) for pattern in DESTRUCTIVE_PATTERNS)
    if is_destructive and not confirm_destructive:
        raise ApprovalRequiredError(
            "Destructive or privileged command detected. Re-run with confirm_destructive=True after explicit user approval."
        )

    if is_destructive and confirm_destructive:
        # Explicit approval granted for non-hard-blocked destructive command
        return

    heads = _extract_command_segments(command)
    if not heads:
        raise ValidationError("Could not parse command executable.")

    allowlist = set(settings.command_allowlist)
    disallowed = [h for h in heads if h not in allowlist]
    if disallowed:
        raise PermissionDeniedError(
            f"Command(s) {disallowed} are not in DESKTOP_MCP_COMMAND_ALLOWLIST."
        )
