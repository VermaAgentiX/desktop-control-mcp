"""Tests for mouse movement, boundary validation, and input event generation."""

from unittest.mock import patch

import pytest

from desktop_mcp.core import mouse
from desktop_mcp.utils.validation import ValidationError, get_virtual_screen_bounds


def test_mouse_move_and_restore():
    orig = mouse.get_mouse_position()
    left, top, right, bottom = get_virtual_screen_bounds()
    target_x = left + max(10, (right - left) // 3)
    target_y = top + max(10, (bottom - top) // 3)
    try:
        res = mouse.mouse_move(target_x, target_y)  # tests default 100ms smooth animation
        assert res["x"] == target_x
        assert res["y"] == target_y
        assert res["duration"] == 0.1
        pos = mouse.get_mouse_position()
        assert pos["x"] == target_x
        assert pos["y"] == target_y
    finally:
        mouse.mouse_move(orig["x"], orig["y"], duration=0.0)


def test_mouse_bounds_validation():
    left, top, right, bottom = get_virtual_screen_bounds()
    with pytest.raises(ValidationError):
        mouse.mouse_move(right + 500, bottom + 500)
    with pytest.raises(ValidationError):
        mouse.mouse_move(left - 500, top - 500)
    with pytest.raises(ValidationError):
        mouse.mouse_click(button="invalid")
    with pytest.raises(ValidationError):
        mouse.mouse_scroll(0)


def test_mouse_click_drag_scroll_events():
    events: list[tuple[int, int]] = []

    def fake_send(flags: int, mouse_data: int = 0) -> None:
        events.append((flags, mouse_data))

    orig = mouse.get_mouse_position()
    try:
        with patch.object(mouse, "_send_mouse_event", side_effect=fake_send):
            click_res = mouse.mouse_click(orig["x"], orig["y"], button="left")
            assert click_res["clicks"] == 1
            assert len(events) == 2

            events.clear()
            dbl_res = mouse.mouse_double_click(orig["x"], orig["y"])
            assert dbl_res["clicks"] == 2
            assert len(events) == 4

            events.clear()
            scroll_res = mouse.mouse_scroll(3, direction="vertical")
            assert scroll_res["amount"] == 3
            assert len(events) == 1

            events.clear()
            drag_res = mouse.mouse_drag(orig["x"], orig["y"], orig["x"] + 20, orig["y"] + 20, duration=0.0)
            assert drag_res["distance_px"] > 0
            assert len(events) == 2
    finally:
        mouse.mouse_move(orig["x"], orig["y"], duration=0.0)
