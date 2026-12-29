"""Tests for optional real-time desktop observer service."""

import time

from desktop_mcp.core.observer import DesktopObserver


def test_observer_start_state_and_clean_stop():
    obs = DesktopObserver(max_events=50)
    try:
        st = obs.start(interval_sec=0.1, detect_screen_changes=False)
        assert st["running"] is True
        time.sleep(0.25)
        state = obs.get_desktop_state()
        assert state["observer"]["running"] is True
        assert "active_window" in state
        assert state["monitor_count"] >= 1
    finally:
        stopped = obs.stop()
        assert stopped["running"] is False
