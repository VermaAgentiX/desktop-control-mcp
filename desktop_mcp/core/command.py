"""Allowlisted and timeout-guarded Windows command execution (PowerShell & CMD)."""

from __future__ import annotations

import os
import subprocess
from typing import Any

from desktop_mcp.config import get_settings
from desktop_mcp.utils.validation import validate_command, validate_path


def _execute_shell(
    argv: list[str],
    command: str,
    timeout_sec: float | None = None,
    working_dir: str | None = None,
    confirm_destructive: bool = False,
) -> dict[str, Any]:
    validate_command(command, confirm_destructive=confirm_destructive)
    settings = get_settings()
    eff_timeout = settings.command_timeout_sec if timeout_sec is None else max(1.0, min(300.0, float(timeout_sec)))

    cwd: str | None = None
    if working_dir:
        cwd = str(validate_path(working_dir, must_exist=True))

    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=flags,
        shell=False,
    )

    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=eff_timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.kill()
        stdout, stderr = proc.communicate()

    return {
        "command": command,
        "exit_code": int(proc.returncode if proc.returncode is not None else -1),
        "stdout": stdout.rstrip("\r\n"),
        "stderr": stderr.rstrip("\r\n"),
        "timed_out": timed_out,
        "timeout_sec": eff_timeout,
    }


def run_powershell(
    command: str,
    timeout_sec: float | None = None,
    working_dir: str | None = None,
    confirm_destructive: bool = False,
) -> dict[str, Any]:
    """Execute an allowlisted PowerShell command non-interactively."""
    return _execute_shell(
        argv=["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        command=command,
        timeout_sec=timeout_sec,
        working_dir=working_dir,
        confirm_destructive=confirm_destructive,
    )


def run_cmd(
    command: str,
    timeout_sec: float | None = None,
    working_dir: str | None = None,
    confirm_destructive: bool = False,
) -> dict[str, Any]:
    """Execute an allowlisted Windows CMD command non-interactively."""
    return _execute_shell(
        argv=["cmd.exe", "/d", "/c", command],
        command=command,
        timeout_sec=timeout_sec,
        working_dir=working_dir,
        confirm_destructive=confirm_destructive,
    )
