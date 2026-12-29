"""Unit tests for VisualContextManager, CoordinateTransform, and ROI screen capture."""

import pytest

from desktop_mcp.core import screen as screen_core
from desktop_mcp.core.context import CoordinateTransform, VisualContextManager


def test_coordinate_transform_exact_mapping():
    t = CoordinateTransform(
        origin_x=300,
        origin_y=150,
        scale_x=1.0,
        scale_y=1.0,
        original_width=800,
        original_height=600,
        image_width=800,
        image_height=600,
    )
    assert t.to_screen(200, 100) == (500, 250)
    rx, ry, inside = t.to_roi(500, 250)
    assert (rx, ry, inside) == (200, 100, True)
    _, _, outside = t.to_roi(50, 50)
    assert outside is False


def test_coordinate_transform_scaled_roi():
    # 1000x500 original ROI downscaled to 500x250 => scale_x = 2.0, scale_y = 2.0
    mgr = VisualContextManager()
    mgr.record_capture(
        {
            "region": {"left": 200, "top": 100, "width": 1000, "height": 500},
            "original_width": 1000,
            "original_height": 500,
            "width": 500,
            "height": 250,
            "bytes_size": 12000,
        },
        is_roi=True,
    )
    mapped = mgr.map_roi_to_screen(150, 75)
    assert (mapped["screen_x"], mapped["screen_y"]) == (500, 250)
    snap = mgr.snapshot()
    assert snap["roi_captures"] == 1
    assert snap["bytes_saved_estimate"] > 0


def test_visual_context_invalidates_on_window_change():
    mgr = VisualContextManager()
    mgr.sync_active_window({"hwnd": 101, "title": "Paint", "process_name": "mspaint.exe", "position": {"left": 0, "top": 0, "right": 1000, "bottom": 800}, "dimensions": {"width": 1000, "height": 800}})
    mgr.set_interface_regions(101, toolbar_bounds={"left": 0, "top": 0, "width": 1000, "height": 120}, canvas_bounds={"left": 50, "top": 130, "width": 900, "height": 600})
    mgr.set_tool_state(selected_tool="oval", foreground_color="indigo")
    assert mgr.snapshot()["canvas_bounds"]["width"] == 900

    # Switching to a different hwnd must clear old app regions and selected tool
    changed = mgr.sync_active_window({"hwnd": 202, "title": "Chrome", "process_name": "chrome.exe", "position": {"left": 0, "top": 0, "right": 1200, "bottom": 900}, "dimensions": {"width": 1200, "height": 900}})
    assert changed is True
    snap = mgr.snapshot()
    assert snap["canvas_bounds"] == {}
    assert snap["toolbar_bounds"] == {}
    assert snap["selected_tool"] == ""


def test_roi_capture_functions_and_dedup():
    screen_core.reset_change_baseline()
    reg = screen_core.capture_screen_region(40, 40, 320, 240, image_format="jpeg", quality=80)
    assert reg["width"] == 320
    assert reg["height"] == 240
    assert reg["coordinate_transform"]["origin_x"] == 40
    assert reg["coordinate_transform"]["origin_y"] == 40
    assert reg["bytes_size"] > 0

    around = screen_core.capture_region_around(100, 100, radius=60, image_format="jpeg")
    assert around["width"] == 120
    assert around["height"] == 120

    # Second identical capture with skip_if_unchanged=True should omit bytes if static
    first = screen_core.capture_screen_region(0, 0, 160, 120, image_format="jpeg", skip_if_unchanged=False)
    second = screen_core.capture_screen_region(0, 0, 160, 120, image_format="jpeg", skip_if_unchanged=True)
    if second["unchanged"]:
        assert second["bytes_size"] == 0
        assert second["data"] == b""
    assert first["image_hash"]

    # Changed-region baseline & diff
    chg1 = screen_core.capture_changed_regions(monitor=1)
    assert "has_changes" in chg1
