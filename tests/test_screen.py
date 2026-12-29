"""Tests for screen observation and MSS screenshot capture."""

import pytest

from desktop_mcp.core import screen
from desktop_mcp.utils.validation import ValidationError


def test_get_screen_info():
    info = screen.get_screen_info(refresh=True)
    assert info["monitor_count"] >= 1
    assert len(info["monitors"]) == info["monitor_count"]
    assert info["virtual_screen"]["width"] > 0
    assert info["virtual_screen"]["height"] > 0
    assert 1 <= info["active_monitor"] <= info["monitor_count"]


def test_capture_screen_jpeg_and_png():
    jpg = screen.capture_screen(image_format="jpeg", quality=75, max_width=800)
    assert jpg["format"] == "jpeg"
    assert jpg["mime_type"] == "image/jpeg"
    assert jpg["width"] <= 800
    assert jpg["bytes_size"] > 100
    assert jpg["data"][:2] == b"\xff\xd8"
    assert jpg["capture_ms"] >= 0
    assert jpg["encode_ms"] >= 0

    png = screen.capture_screen(image_format="png", max_width=640)
    assert png["format"] == "png"
    assert png["mime_type"] == "image/png"
    assert png["data"][:8] == b"\x89PNG\r\n\x1a\n"


def test_capture_region_and_validation():
    region = {"left": 0, "top": 0, "width": 320, "height": 240}
    res = screen.capture_screen(region=region, image_format="jpeg", max_width=0)
    assert res["width"] == 320
    assert res["height"] == 240

    with pytest.raises(ValidationError):
        screen.capture_screen(image_format="bmp")

    with pytest.raises(ValidationError):
        screen.capture_screen(quality=150)

    with pytest.raises(ValidationError):
        screen.capture_screen(region={"left": 0, "top": 0, "width": -10, "height": 100})
