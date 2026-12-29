"""Tests for keyboard validation, hotkey generation, and Unicode SendInput."""

from unittest.mock import patch

import pytest

from desktop_mcp.core import keyboard
from desktop_mcp.utils.validation import ValidationError


def test_keyboard_write_and_type_events():
    captured = []

    def fake_send(inputs):
        captured.extend(inputs)

    with patch.object(keyboard, "_send_inputs", side_effect=fake_send):
        res = keyboard.keyboard_write("Hi!\n")
        assert res["characters"] == 4
        # 'H' (shift+h = 4) + 'i' (2) + '!' (shift+1 = 4) + '\n' (2) = 12 inputs
        assert len(captured) == 12

        captured.clear()
        res2 = keyboard.keyboard_type("abc")
        assert res2["characters"] == 3
        assert len(captured) == 6


def test_keyboard_hotkey_and_press():
    captured = []

    def fake_send(inputs):
        captured.extend(inputs)

    with patch.object(keyboard, "_send_inputs", side_effect=fake_send):
        res = keyboard.keyboard_hotkey(["ctrl", "c"])
        assert res["keys"] == ["ctrl", "c"]
        # 2 keydowns + 2 keyups
        assert len(captured) == 4

        captured.clear()
        res_str = keyboard.keyboard_hotkey("win+r")
        assert res_str["keys"] == ["win", "r"]
        assert len(captured) == 4

        captured.clear()
        press_res = keyboard.keyboard_press("enter", presses=2)
        assert press_res["key"] == "enter"
        assert press_res["presses"] == 2
        assert len(captured) == 4


def test_keyboard_struct_size():
    import ctypes
    from desktop_mcp.core import mouse

    assert ctypes.sizeof(keyboard._INPUT) == ctypes.sizeof(mouse._INPUT)


def test_keyboard_release_all_and_validation():
    res = keyboard.keyboard_release_all()
    assert res["released_modifiers"] > 0

    with pytest.raises(ValidationError):
        keyboard.keyboard_press("not_a_valid_key_name")

    with pytest.raises(ValidationError):
        keyboard.keyboard_hotkey([])
