"""Tests for allowlisted command execution, timeouts, and security guards."""

import pytest

from desktop_mcp.core import command
from desktop_mcp.utils.validation import ApprovalRequiredError, PermissionDeniedError


def test_run_powershell_and_cmd():
    ps = command.run_powershell("Write-Output 'ok-ps'")
    assert ps["exit_code"] == 0
    assert ps["stdout"] == "ok-ps"
    assert ps["timed_out"] is False

    cmd_res = command.run_cmd("echo ok-cmd")
    assert cmd_res["exit_code"] == 0
    assert "ok-cmd" in cmd_res["stdout"]


def test_command_allowlist_and_destructive_guards():
    with pytest.raises(PermissionDeniedError):
        command.run_powershell("Invoke-WebRequest https://example.com")

    with pytest.raises(ApprovalRequiredError):
        command.run_powershell("Remove-Item C:\\Temp\\nonexistent.txt")

    with pytest.raises(PermissionDeniedError):
        command.run_powershell("Set-MpPreference -DisableRealtimeMonitoring $true", confirm_destructive=True)

    with pytest.raises(PermissionDeniedError):
        command.run_cmd("diskpart", confirm_destructive=True)


def test_command_timeout():
    res = command.run_powershell(
        "python -c \"import time; time.sleep(5)\"",
        timeout_sec=1.0,
    )
    assert res["timed_out"] is True
