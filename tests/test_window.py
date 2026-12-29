"""Tests for Windows window enumeration and active window detection."""

import pytest

from desktop_mcp.core import window
from desktop_mcp.utils.validation import ValidationError


def test_get_active_window():
    active = window.get_active_window(refresh=True)
    assert "hwnd" in active
    assert "title" in active
    assert "process_name" in active
    assert "dimensions" in active
    assert "position" in active


def test_get_open_windows():
    windows = window.get_open_windows(include_minimized=True, limit=50, refresh=True)
    assert isinstance(windows, list)
    assert len(windows) >= 1
    first = windows[0]
    assert first["hwnd"] > 0
    assert first["title"] != ""


def test_focus_window_validation():
    with pytest.raises(ValidationError):
        window.focus_window()
    with pytest.raises(LookupError):
        window.focus_window(title_contains="__NON_EXISTENT_WINDOW_XYZ_12345__")
