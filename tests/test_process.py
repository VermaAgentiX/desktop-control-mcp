"""Tests for process enumeration, safety guards, and safe ephemeral launch/close."""

import sys
import time

import psutil
import pytest

from desktop_mcp.core import process
from desktop_mcp.utils.validation import ApprovalRequiredError, PermissionDeniedError


def test_get_running_processes_and_info():
    procs = process.get_running_processes(limit=20, sort_by="memory")
    assert len(procs) >= 1
    assert procs[0]["pid"] > 0

    info = process.get_process_info("python")
    assert info["running"] is True
    assert info["instance_count"] >= 1


def test_close_application_safety_guards():
    with pytest.raises(PermissionDeniedError):
        process.close_application("csrss.exe")

    with pytest.raises(PermissionDeniedError):
        process.close_application("explorer.exe")

    with pytest.raises(ApprovalRequiredError):
        process.close_application("notepad.exe", force=True, confirm=False)


def test_open_and_terminate_ephemeral_python():
    res = process.open_application(
        sys.executable,
        arguments=["-c", "import time; time.sleep(30)"],
        wait_for_window=False,
    )
    pid = res["pid"]
    assert res["running"] is True
    try:
        assert psutil.pid_exists(pid)
    finally:
        if psutil.pid_exists(pid):
            p = psutil.Process(pid)
            p.terminate()
            p.wait(timeout=3)
