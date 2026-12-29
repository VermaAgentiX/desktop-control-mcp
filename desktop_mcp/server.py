"""Octopus Desktop Control MCP Server built on FastMCP."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Annotated, Any, AsyncIterator

import mcp.types as mcp_types
from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from fastmcp.utilities.types import Image
from pydantic import Field

from desktop_mcp import __version__
from desktop_mcp.config import get_settings, set_dpi_awareness
from desktop_mcp.core import agent_policy as policy_core
from desktop_mcp.core import command as cmd_core
from desktop_mcp.core import creative as creative_core
from desktop_mcp.core import filesystem as fs_core
from desktop_mcp.core import keyboard as kb_core
from desktop_mcp.core import mouse as mouse_core
from desktop_mcp.core import perception as perc_core
from desktop_mcp.core import process as proc_core
from desktop_mcp.core import screen as screen_core
from desktop_mcp.core import system as sys_core
from desktop_mcp.core import window as win_core
from desktop_mcp.core.context import get_visual_context as get_vc_manager
from desktop_mcp.core.observer import get_observer
from desktop_mcp.core.ui_inspector import get_ui_engine
from desktop_mcp.utils.cache import get_cache
from desktop_mcp.utils.performance import (
    elapsed_ms,
    error_response,
    get_performance_tracker,
    now_ns,
    ok_response,
)
from desktop_mcp.utils.safety import (
    configure_logging,
    get_coordinator,
    get_emergency_stop,
)

set_dpi_awareness()
logger = configure_logging()


@asynccontextmanager
async def _lifespan(_: FastMCP) -> AsyncIterator[None]:
    settings = get_settings()
    logger.info("Starting Octopus Desktop Control MCP v%s", __version__)
    # Pre-initialize coordinator and optional desktop observer
    get_coordinator()
    observer = get_observer()
    if settings.observation_enabled:
        observer.start(interval_sec=settings.observation_interval_sec)
        logger.info("Desktop observer started (interval=%.2fs)", settings.observation_interval_sec)
    try:
        yield
    finally:
        logger.info("Shutting down Octopus Desktop Control MCP")
        observer.stop()
        sys_core.shutdown_gpu_monitor()
        get_ui_engine().shutdown()
        get_coordinator().shutdown()


mcp = FastMCP(
    name="Octopus Desktop Control MCP",
    version=__version__,
    instructions=(
        "Real-time Windows desktop automation server. Follow OBSERVE -> UNDERSTAND -> PLAN -> "
        "EXECUTE -> VERIFY. Prefer UI Automation tools (get_ui_tree, find_ui_element, "
        "click_ui_element, set_ui_element_value) over raw coordinate clicking when controls are exposed."
    ),
    lifespan=_lifespan,
)


async def _exec_blocking(op_name: str, func: Any, *args: Any, timeout: float | None = None, **kwargs: Any) -> dict[str, Any]:
    start = now_ns()
    tracker = get_performance_tracker()
    try:
        result = await get_coordinator().run_blocking(func, *args, timeout=timeout, **kwargs)
        ms = elapsed_ms(start)
        tracker.record(op_name, ms, success=True)
        if isinstance(result, dict):
            return ok_response(result, ms)
        return ok_response({"result": result}, ms)
    except Exception as exc:
        ms = elapsed_ms(start)
        tracker.record(op_name, ms, success=False)
        logger.warning("Operation %s failed: %s: %s", op_name, type(exc).__name__, exc)
        return error_response(str(exc), ms, error_type=type(exc).__name__)


async def _exec_input(op_name: str, func: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
    start = now_ns()
    tracker = get_performance_tracker()
    try:
        result = await get_coordinator().run_input_action(func, *args, **kwargs)
        ms = elapsed_ms(start)
        tracker.record(op_name, ms, success=True)
        get_observer().mark_activity()
        res_dict = result if isinstance(result, dict) else {"result": result}
        get_vc_manager().record_action(op_name, res_dict)
        return ok_response(res_dict, ms)
    except Exception as exc:
        ms = elapsed_ms(start)
        tracker.record(op_name, ms, success=False)
        logger.warning("Input operation %s failed: %s: %s", op_name, type(exc).__name__, exc)
        return error_response(str(exc), ms, error_type=type(exc).__name__)


async def _exec_uia(op_name: str, func: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
    start = now_ns()
    tracker = get_performance_tracker()
    try:
        result = await get_ui_engine().run(func, *args, **kwargs)
        ms = elapsed_ms(start)
        tracker.record(op_name, ms, success=True)
        return ok_response(result if isinstance(result, dict) else {"result": result}, ms)
    except Exception as exc:
        ms = elapsed_ms(start)
        tracker.record(op_name, ms, success=False)
        logger.warning("UIA operation %s failed: %s: %s", op_name, type(exc).__name__, exc)
        return error_response(str(exc), ms, error_type=type(exc).__name__)


# =============================================================================
# A. Screen Observation Tools
# =============================================================================


@mcp.tool()
async def get_screen_info(refresh: bool = False) -> dict[str, Any]:
    """Return screen resolution, display dimensions, monitor count, and active monitor."""
    return await _exec_blocking("get_screen_info", screen_core.get_screen_info, refresh=refresh)


async def _exec_capture(op_name: str, func: Any, *args: Any, **kwargs: Any) -> ToolResult:
    """Shared wrapper for screenshot/ROI tools returning ImageContent + coordinate transform metadata."""
    start = now_ns()
    tracker = get_performance_tracker()
    try:
        res = await get_coordinator().run_blocking(func, *args, **kwargs)
        ms = elapsed_ms(start)
        tracker.record(op_name, ms, success=True)

        meta = {k: v for k, v in res.items() if k != "data"}
        meta["ok"] = True
        meta["execution_ms"] = ms

        content: list[Any] = []
        raw_data = res.get("data") or b""
        if raw_data:
            img_block = Image(data=raw_data, format=res["format"]).to_image_content(
                mime_type=res["mime_type"]
            )
            content.append(img_block)
        content.append(mcp_types.TextContent(type="text", text=json.dumps(meta)))
        return ToolResult(content=content, structured_content=meta)
    except Exception as exc:
        ms = elapsed_ms(start)
        tracker.record(op_name, ms, success=False)
        err = error_response(str(exc), ms, error_type=type(exc).__name__)
        return ToolResult(
            content=[mcp_types.TextContent(type="text", text=json.dumps(err))],
            structured_content=err,
            is_error=True,
        )


@mcp.tool()
async def capture_screen(
    region: Annotated[dict[str, int] | None, Field(description="Optional region {left, top, width, height}.")] = None,
    monitor: Annotated[int | None, Field(description="Monitor index (1=primary, 0=all monitors).")] = None,
    image_format: Annotated[str | None, Field(description="Image format: 'jpeg' or 'png'.")] = None,
    quality: Annotated[int | None, Field(ge=1, le=95, description="JPEG quality (1-95).")] = None,
    max_width: Annotated[int | None, Field(ge=0, le=7680, description="Downscale width cap (0 disables resize).")] = None,
    scale: Annotated[float | None, Field(ge=0.05, le=1.0, description="Optional explicit scale factor (0.05-1.0).")] = None,
    skip_if_unchanged: Annotated[bool, Field(description="If true, omit redundant image payload when frame matches last hash.")] = False,
) -> ToolResult:
    """Capture desktop or region screenshot via MSS (prefer ROI tools below when full desktop isn't needed)."""
    return await _exec_capture(
        "capture_screen",
        screen_core.capture_screen,
        region=region,
        monitor=monitor,
        image_format=image_format,
        quality=quality,
        max_width=max_width,
        scale=scale,
        skip_if_unchanged=skip_if_unchanged,
    )


@mcp.tool()
async def capture_screen_region(
    x: int,
    y: int,
    width: Annotated[int, Field(ge=1, le=7680)],
    height: Annotated[int, Field(ge=1, le=4320)],
    image_format: str | None = None,
    quality: Annotated[int | None, Field(ge=1, le=95)] = None,
    max_width: Annotated[int | None, Field(ge=0, le=7680)] = None,
    skip_if_unchanged: bool = False,
) -> ToolResult:
    """Capture a specific desktop ROI (x, y, width, height) with exact ROI-to-screen coordinate transform."""
    return await _exec_capture(
        "capture_screen_region",
        screen_core.capture_screen_region,
        x=x,
        y=y,
        width=width,
        height=height,
        image_format=image_format,
        quality=quality,
        max_width=max_width,
        skip_if_unchanged=skip_if_unchanged,
    )


@mcp.tool()
async def capture_active_window(
    padding: Annotated[int, Field(ge=0, le=200)] = 0,
    image_format: str | None = None,
    quality: Annotated[int | None, Field(ge=1, le=95)] = None,
    max_width: Annotated[int | None, Field(ge=0, le=7680)] = None,
    skip_if_unchanged: bool = False,
) -> ToolResult:
    """Capture only the active foreground window instead of the entire desktop."""
    return await _exec_capture(
        "capture_active_window",
        screen_core.capture_active_window,
        padding=padding,
        image_format=image_format,
        quality=quality,
        max_width=max_width,
        skip_if_unchanged=skip_if_unchanged,
    )


@mcp.tool()
async def capture_element(
    element_id: str,
    padding: Annotated[int, Field(ge=0, le=100)] = 4,
    image_format: str | None = None,
    quality: Annotated[int | None, Field(ge=1, le=95)] = None,
    skip_if_unchanged: bool = False,
) -> ToolResult:
    """Capture a tight ROI around a cached UI Automation element."""
    return await _exec_capture(
        "capture_element",
        screen_core.capture_element,
        element_id=element_id,
        padding=padding,
        image_format=image_format,
        quality=quality,
        skip_if_unchanged=skip_if_unchanged,
    )


@mcp.tool()
async def capture_region_around(
    x: int,
    y: int,
    radius: Annotated[int, Field(ge=10, le=1500)] = 150,
    image_format: str | None = None,
    quality: Annotated[int | None, Field(ge=1, le=95)] = None,
    skip_if_unchanged: bool = False,
) -> ToolResult:
    """Capture a local ROI centered at desktop coordinate (x, y) with given pixel radius."""
    return await _exec_capture(
        "capture_region_around",
        screen_core.capture_region_around,
        x=x,
        y=y,
        radius=radius,
        image_format=image_format,
        quality=quality,
        skip_if_unchanged=skip_if_unchanged,
    )


@mcp.tool()
async def capture_toolbar_region(
    hwnd: int | None = None,
    refresh: bool = False,
    image_format: str | None = None,
    quality: Annotated[int | None, Field(ge=1, le=95)] = None,
) -> ToolResult:
    """Detect via UIA and capture only the active window's toolbar/ribbon region."""
    return await _exec_capture(
        "capture_toolbar_region",
        screen_core.capture_toolbar_region,
        hwnd=hwnd,
        refresh=refresh,
        image_format=image_format,
        quality=quality,
    )


@mcp.tool()
async def capture_canvas_region(
    hwnd: int | None = None,
    refresh: bool = False,
    image_format: str | None = None,
    quality: Annotated[int | None, Field(ge=1, le=95)] = None,
    max_width: Annotated[int | None, Field(ge=0, le=7680)] = None,
) -> ToolResult:
    """Detect via UIA and capture only the active drawing/editor canvas region."""
    return await _exec_capture(
        "capture_canvas_region",
        screen_core.capture_canvas_region,
        hwnd=hwnd,
        refresh=refresh,
        image_format=image_format,
        quality=quality,
        max_width=max_width,
    )


@mcp.tool()
async def capture_changed_regions(
    monitor: int = 1,
    padding: Annotated[int, Field(ge=0, le=200)] = 16,
    min_area: Annotated[int, Field(ge=16, le=100000)] = 64,
    image_format: str | None = None,
    quality: Annotated[int | None, Field(ge=1, le=95)] = None,
) -> ToolResult:
    """Detect pixel diffs since last baseline and return only the tight bounding ROI of changes."""
    return await _exec_capture(
        "capture_changed_regions",
        screen_core.capture_changed_regions,
        monitor=monitor,
        padding=padding,
        min_area=min_area,
        image_format=image_format,
        quality=quality,
    )


@mcp.tool()
async def get_active_window(refresh: bool = False) -> dict[str, Any]:
    """Return active window title, process name, window handle (hwnd), dimensions, and position."""
    return await _exec_blocking("get_active_window", win_core.get_active_window, refresh=refresh)


@mcp.tool()
async def get_open_windows(
    include_minimized: bool = False,
    limit: Annotated[int, Field(ge=1, le=500)] = 100,
    refresh: bool = False,
) -> dict[str, Any]:
    """List visible application windows with titles, handles, dimensions, and process info."""
    start = now_ns()
    tracker = get_performance_tracker()
    try:
        windows = await get_coordinator().run_blocking(
            win_core.get_open_windows,
            include_minimized=include_minimized,
            limit=limit,
            refresh=refresh,
        )
        ms = elapsed_ms(start)
        tracker.record("get_open_windows", ms, success=True)
        return ok_response({"count": len(windows), "windows": windows}, ms)
    except Exception as exc:
        ms = elapsed_ms(start)
        tracker.record("get_open_windows", ms, success=False)
        return error_response(str(exc), ms, error_type=type(exc).__name__)


@mcp.tool()
async def focus_window(
    hwnd: int | None = None,
    title_contains: str | None = None,
    process_name: str | None = None,
) -> dict[str, Any]:
    """Bring a window matching hwnd, title substring, or process name to the foreground."""
    return await _exec_blocking(
        "focus_window",
        win_core.focus_window,
        hwnd=hwnd,
        title_contains=title_contains,
        process_name=process_name,
    )


# =============================================================================
# B. Mouse Control Tools
# =============================================================================


@mcp.tool()
async def mouse_move(
    x: int,
    y: int,
    duration: Annotated[float, Field(ge=0.0, le=10.0)] = 0.1,
) -> dict[str, Any]:
    """Move mouse cursor to absolute coordinates (x, y) (100ms smooth animation by default)."""
    return await _exec_input("mouse_move", mouse_core.mouse_move, x=x, y=y, duration=duration)


@mcp.tool()
async def mouse_click(
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    clicks: Annotated[int, Field(ge=1, le=5)] = 1,
    duration: Annotated[float, Field(ge=0.0, le=10.0)] = 0.1,
) -> dict[str, Any]:
    """Animate cursor to (x, y) in 100ms (default) and click ('left', 'right', or 'middle')."""
    return await _exec_input(
        "mouse_click",
        mouse_core.mouse_click,
        x=x,
        y=y,
        button=button,
        clicks=clicks,
        duration=duration,
    )


@mcp.tool()
async def mouse_double_click(
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    duration: Annotated[float, Field(ge=0.0, le=10.0)] = 0.1,
) -> dict[str, Any]:
    """Animate cursor to (x, y) in 100ms (default) and double-click."""
    return await _exec_input(
        "mouse_double_click",
        mouse_core.mouse_double_click,
        x=x,
        y=y,
        button=button,
        duration=duration,
    )


@mcp.tool()
async def mouse_drag(
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
    duration: Annotated[float, Field(ge=0.0, le=10.0)] = 0.15,
    button: str = "left",
) -> dict[str, Any]:
    """Drag mouse from (start_x, start_y) to (end_x, end_y)."""
    return await _exec_input(
        "mouse_drag",
        mouse_core.mouse_drag,
        start_x=start_x,
        start_y=start_y,
        end_x=end_x,
        end_y=end_y,
        duration=duration,
        button=button,
    )


@mcp.tool()
async def mouse_scroll(
    amount: int,
    x: int | None = None,
    y: int | None = None,
    direction: str = "vertical",
    duration: Annotated[float, Field(ge=0.0, le=10.0)] = 0.1,
) -> dict[str, Any]:
    """Scroll mouse wheel vertically or horizontally (animates to x, y in 100ms if given)."""
    return await _exec_input(
        "mouse_scroll",
        mouse_core.mouse_scroll,
        amount=amount,
        x=x,
        y=y,
        direction=direction,
        duration=duration,
    )


@mcp.tool()
async def get_mouse_position() -> dict[str, Any]:
    """Return current mouse cursor position (x, y) in desktop pixels."""
    return await _exec_blocking("get_mouse_position", mouse_core.get_mouse_position)


# =============================================================================
# C. Keyboard Control Tools
# =============================================================================


@mcp.tool()
async def keyboard_type(
    text: str,
    interval: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0,
) -> dict[str, Any]:
    """Type text string quickly using native Win32 Unicode SendInput."""
    return await _exec_input("keyboard_type", kb_core.keyboard_type, text=text, interval=interval)


@mcp.tool()
async def keyboard_press(
    key: str,
    presses: Annotated[int, Field(ge=1, le=50)] = 1,
    interval: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0,
) -> dict[str, Any]:
    """Press and release a validated key (e.g. 'enter', 'tab', 'escape', 'f5', 'a')."""
    return await _exec_input(
        "keyboard_press", kb_core.keyboard_press, key=key, presses=presses, interval=interval
    )


@mcp.tool()
async def keyboard_hotkey(keys: list[str] | str) -> dict[str, Any]:
    """Execute a keyboard shortcut such as ['ctrl', 'c'], ['alt', 'tab'], ['win', 'r'], or 'ctrl+v'."""
    return await _exec_input("keyboard_hotkey", kb_core.keyboard_hotkey, keys=keys)


@mcp.tool()
async def keyboard_write(
    text: str,
    interval: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0,
) -> dict[str, Any]:
    """Write arbitrary Unicode text without artificial delays."""
    return await _exec_input("keyboard_write", kb_core.keyboard_write, text=text, interval=interval)


@mcp.tool()
async def keyboard_release_all() -> dict[str, Any]:
    """Release all modifier keys (Ctrl, Shift, Alt, Win) to recover from stuck input states."""
    return await _exec_blocking("keyboard_release_all", kb_core.keyboard_release_all)


# =============================================================================
# D. UI Automation Tools
# =============================================================================


@mcp.tool()
async def get_ui_tree(
    hwnd: int | None = None,
    max_depth: Annotated[int | None, Field(ge=1, le=12)] = None,
    max_elements: Annotated[int | None, Field(ge=10, le=1000)] = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Inspect accessible UI Automation tree for the foreground or specified window (cached)."""
    engine = get_ui_engine()
    return await _exec_uia(
        "get_ui_tree",
        engine.get_ui_tree_sync,
        hwnd=hwnd,
        max_depth=max_depth,
        max_elements=max_elements,
        refresh=refresh,
    )


@mcp.tool()
async def find_ui_element(
    name: str | None = None,
    automation_id: str | None = None,
    control_type: str | None = None,
    hwnd: int | None = None,
    exact: bool = False,
    refresh: bool = False,
) -> dict[str, Any]:
    """Find UI Automation elements matching name, automation_id, or control_type."""
    engine = get_ui_engine()
    return await _exec_uia(
        "find_ui_element",
        engine.find_ui_element_sync,
        name=name,
        automation_id=automation_id,
        control_type=control_type,
        hwnd=hwnd,
        exact=exact,
        refresh=refresh,
    )


@mcp.tool()
async def click_ui_element(element_id: str) -> dict[str, Any]:
    """Click or invoke a UI element by cached element_id (prefers UIA Invoke/Toggle/Select)."""
    get_emergency_stop().check()
    engine = get_ui_engine()
    return await _exec_uia("click_ui_element", engine.click_ui_element_sync, element_id=element_id)


@mcp.tool()
async def read_ui_element(element_id: str) -> dict[str, Any]:
    """Read text, value, toggle state, and bounds of a cached UI element."""
    engine = get_ui_engine()
    return await _exec_uia("read_ui_element", engine.read_ui_element_sync, element_id=element_id)


@mcp.tool()
async def set_ui_element_value(element_id: str, value: str) -> dict[str, Any]:
    """Set value/text of an editable UI element via ValuePattern or focus+write fallback."""
    get_emergency_stop().check()
    engine = get_ui_engine()
    return await _exec_uia(
        "set_ui_element_value",
        engine.set_ui_element_value_sync,
        element_id=element_id,
        value=value,
    )


# =============================================================================
# E. Application Management Tools
# =============================================================================


@mcp.tool()
async def open_application(
    app_path: str,
    arguments: str | list[str] | None = None,
    working_dir: str | None = None,
    wait_for_window: bool = False,
    timeout_sec: Annotated[float, Field(ge=0.5, le=30.0)] = 8.0,
) -> dict[str, Any]:
    """Launch a Windows application or executable (supports friendly names like 'chrome', 'vscode', 'explorer')."""
    return await _exec_blocking(
        "open_application",
        proc_core.open_application,
        app_path=app_path,
        arguments=arguments,
        working_dir=working_dir,
        wait_for_window=wait_for_window,
        timeout_sec=timeout_sec,
        timeout=max(get_settings().action_timeout_sec, timeout_sec + 2.0),
    )


@mcp.tool()
async def close_application(
    process_name: str,
    force: bool = False,
    confirm: bool = False,
) -> dict[str, Any]:
    """Close an application gracefully (or force-terminate with force=True, confirm=True). Blocks critical OS processes."""
    return await _exec_blocking(
        "close_application",
        proc_core.close_application,
        process_name=process_name,
        force=force,
        confirm=confirm,
    )


@mcp.tool()
async def get_running_processes(
    limit: Annotated[int, Field(ge=1, le=500)] = 80,
    sort_by: str = "memory",
    filter_name: str | None = None,
) -> dict[str, Any]:
    """List running Windows processes sorted by memory, cpu, pid, or name."""
    start = now_ns()
    tracker = get_performance_tracker()
    try:
        procs = await get_coordinator().run_blocking(
            proc_core.get_running_processes,
            limit=limit,
            sort_by=sort_by,
            filter_name=filter_name,
        )
        ms = elapsed_ms(start)
        tracker.record("get_running_processes", ms, success=True)
        return ok_response({"count": len(procs), "processes": procs}, ms)
    except Exception as exc:
        ms = elapsed_ms(start)
        tracker.record("get_running_processes", ms, success=False)
        return error_response(str(exc), ms, error_type=type(exc).__name__)


@mcp.tool()
async def get_process_info(process_name: str) -> dict[str, Any]:
    """Return detailed runtime info for all instances matching process_name."""
    return await _exec_blocking("get_process_info", proc_core.get_process_info, process_name=process_name)


# =============================================================================
# F. System Monitoring Tools
# =============================================================================


@mcp.tool()
async def get_system_info() -> dict[str, Any]:
    """Return OS, CPU, memory, uptime, Python, and GPU summary."""
    return await _exec_blocking("get_system_info", sys_core.get_system_info)


@mcp.tool()
async def get_cpu_usage(
    per_cpu: bool = False,
    interval: Annotated[float, Field(ge=0.0, le=5.0)] = 0.0,
) -> dict[str, Any]:
    """Return current CPU utilization percentage and frequency."""
    return await _exec_blocking("get_cpu_usage", sys_core.get_cpu_usage, per_cpu=per_cpu, interval=interval)


@mcp.tool()
async def get_memory_usage() -> dict[str, Any]:
    """Return physical RAM and swap memory usage."""
    return await _exec_blocking("get_memory_usage", sys_core.get_memory_usage)


@mcp.tool()
async def get_gpu_usage() -> dict[str, Any]:
    """Return GPU utilization, VRAM usage, and temperature (reports unavailable gracefully if unsupported)."""
    return await _exec_blocking("get_gpu_usage", sys_core.get_gpu_usage)


@mcp.tool()
async def get_disk_usage(path: str | None = None) -> dict[str, Any]:
    """Return disk partition usage and global I/O counters."""
    return await _exec_blocking("get_disk_usage", sys_core.get_disk_usage, path=path)


@mcp.tool()
async def get_network_usage() -> dict[str, Any]:
    """Return network bytes/packets counters, active interfaces, and throughput rates."""
    return await _exec_blocking("get_network_usage", sys_core.get_network_usage)


# =============================================================================
# G. File Management Tools
# =============================================================================


@mcp.tool()
async def list_directory(
    path: str,
    include_hidden: bool = False,
    limit: Annotated[int, Field(ge=1, le=2000)] = 200,
) -> dict[str, Any]:
    """List directory contents inside permitted directories."""
    return await _exec_blocking(
        "list_directory", fs_core.list_directory, path=path, include_hidden=include_hidden, limit=limit
    )


@mcp.tool()
async def read_file(
    path: str,
    max_bytes: Annotated[int, Field(ge=1, le=5242880)] = 262144,
    encoding: str = "utf-8",
) -> dict[str, Any]:
    """Read a text file inside permitted directories."""
    return await _exec_blocking(
        "read_file", fs_core.read_file, path=path, max_bytes=max_bytes, encoding=encoding
    )


@mcp.tool()
async def create_directory(path: str) -> dict[str, Any]:
    """Create a directory inside permitted directories."""
    return await _exec_blocking("create_directory", fs_core.create_directory, path=path)


@mcp.tool()
async def move_file(source: str, destination: str, overwrite: bool = False) -> dict[str, Any]:
    """Move or rename a file or directory within permitted directories."""
    return await _exec_blocking(
        "move_file", fs_core.move_file, source=source, destination=destination, overwrite=overwrite
    )


@mcp.tool()
async def copy_file(source: str, destination: str, overwrite: bool = False) -> dict[str, Any]:
    """Copy a file or directory within permitted directories."""
    return await _exec_blocking(
        "copy_file", fs_core.copy_file, source=source, destination=destination, overwrite=overwrite
    )


@mcp.tool()
async def delete_file(path: str, confirm: bool = False) -> dict[str, Any]:
    """Delete a file or directory within permitted directories. Requires explicit confirm=True."""
    return await _exec_blocking("delete_file", fs_core.delete_file, path=path, confirm=confirm)


# =============================================================================
# H. Command Execution Tools
# =============================================================================


@mcp.tool()
async def run_powershell(
    command: str,
    timeout_sec: Annotated[float | None, Field(ge=1.0, le=300.0)] = None,
    working_dir: str | None = None,
    confirm_destructive: bool = False,
) -> dict[str, Any]:
    """Run an allowlisted PowerShell command with timeout enforcement and safety checks."""
    eff_timeout = (timeout_sec or get_settings().command_timeout_sec) + 2.0
    return await _exec_blocking(
        "run_powershell",
        cmd_core.run_powershell,
        command=command,
        timeout_sec=timeout_sec,
        working_dir=working_dir,
        confirm_destructive=confirm_destructive,
        timeout=eff_timeout,
    )


@mcp.tool()
async def run_cmd(
    command: str,
    timeout_sec: Annotated[float | None, Field(ge=1.0, le=300.0)] = None,
    working_dir: str | None = None,
    confirm_destructive: bool = False,
) -> dict[str, Any]:
    """Run an allowlisted Windows CMD command with timeout enforcement and safety checks."""
    eff_timeout = (timeout_sec or get_settings().command_timeout_sec) + 2.0
    return await _exec_blocking(
        "run_cmd",
        cmd_core.run_cmd,
        command=command,
        timeout_sec=timeout_sec,
        working_dir=working_dir,
        confirm_destructive=confirm_destructive,
        timeout=eff_timeout,
    )


# =============================================================================
# I. Realtime Observation, Safety, & Health Tools
# =============================================================================


@mcp.tool()
async def start_observation(
    interval_sec: Annotated[float | None, Field(ge=0.1, le=30.0)] = None,
    detect_screen_changes: bool = False,
) -> dict[str, Any]:
    """Start the background desktop observation service (tracks window changes and process events)."""
    return await _exec_blocking(
        "start_observation",
        get_observer().start,
        interval_sec=interval_sec,
        detect_screen_changes=detect_screen_changes,
    )


@mcp.tool()
async def stop_observation() -> dict[str, Any]:
    """Stop the background desktop observation service."""
    return await _exec_blocking("stop_observation", get_observer().stop)


@mcp.tool()
async def get_desktop_state() -> dict[str, Any]:
    """Return lightweight real-time desktop state (observer status, active window, monitor info, recent events)."""
    return await _exec_blocking("get_desktop_state", get_observer().get_desktop_state)


@mcp.tool()
async def get_observation_events(
    limit: Annotated[int, Field(ge=1, le=200)] = 30,
) -> dict[str, Any]:
    """Return buffered desktop observation events (window changes, process launches/exits, screen diffs)."""
    start = now_ns()
    events = get_observer().get_events(limit=limit)
    ms = elapsed_ms(start)
    return ok_response({"count": len(events), "events": events}, ms)


@mcp.tool()
async def emergency_stop(reason: str = "Emergency stop triggered") -> dict[str, Any]:
    """Immediately halt all mouse/keyboard input automation and release any held modifier keys."""
    start = now_ns()
    get_emergency_stop().trigger(reason=reason)
    kb_core.keyboard_release_all()
    ms = elapsed_ms(start)
    logger.warning("EMERGENCY STOP ACTIVATED: %s", reason)
    return ok_response({"stopped": True, "reason": reason}, ms)


@mcp.tool()
async def reset_emergency_stop() -> dict[str, Any]:
    """Clear the emergency stop latch so input automation can resume."""
    start = now_ns()
    get_emergency_stop().reset()
    ms = elapsed_ms(start)
    logger.info("Emergency stop latch reset")
    return ok_response({"stopped": False}, ms)


@mcp.tool()
async def health_check() -> dict[str, Any]:
    """Return server health, emergency stop status, cache stats, visual context stats, and latencies."""
    start = now_ns()
    settings = get_settings()
    vc = get_vc_manager().snapshot()
    payload = {
        "status": "healthy",
        "version": __version__,
        "emergency_stop": get_emergency_stop().is_stopped(),
        "observer": get_observer().status(),
        "cache": get_cache().stats(),
        "visual_context": {
            "active_application": vc["active_application"],
            "active_hwnd": vc["active_hwnd"],
            "full_screen_captures": vc["full_screen_captures"],
            "roi_captures": vc["roi_captures"],
            "roi_usage_ratio": vc["roi_usage_ratio"],
            "skipped_identical_captures": vc["skipped_identical_captures"],
            "bytes_saved_estimate": vc["bytes_saved_estimate"],
        },
        "permitted_dirs": settings.permitted_dirs,
        "performance": get_performance_tracker().summary(),
    }
    return ok_response(payload, elapsed_ms(start))


# =============================================================================
# J. Visual Context, Perception, Policy & Creative Control Tools
# =============================================================================


@mcp.tool()
async def detect_interface_regions(
    hwnd: int | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Identify toolbar, canvas, and tool-group regions via UIA without taking screenshots."""
    return await _exec_blocking(
        "detect_interface_regions",
        perc_core.detect_interface_regions,
        hwnd=hwnd,
        refresh=refresh,
    )


@mcp.tool()
async def read_text_in_region(
    x: int,
    y: int,
    width: Annotated[int, Field(ge=1, le=7680)],
    height: Annotated[int, Field(ge=1, le=4320)],
    prefer_uia: bool = True,
) -> dict[str, Any]:
    """Read text in a desktop ROI using UIA first, falling back to Windows OCR with desktop coords."""
    return await _exec_blocking(
        "read_text_in_region",
        perc_core.read_text_in_region,
        x=x,
        y=y,
        width=width,
        height=height,
        prefer_uia=prefer_uia,
    )


@mcp.tool()
async def get_visual_context() -> dict[str, Any]:
    """Return current visual context: active app, window/canvas/toolbar bounds, tool state, and transform."""
    start = now_ns()
    return ok_response(get_vc_manager().snapshot(), elapsed_ms(start))


@mcp.tool()
async def map_roi_coordinates(
    roi_x: float,
    roi_y: float,
    origin_x: int | None = None,
    origin_y: int | None = None,
    scale_x: float | None = None,
    scale_y: float | None = None,
) -> dict[str, Any]:
    """Convert image-local (roi_x, roi_y) coordinates into exact Windows desktop (screen_x, screen_y)."""
    start = now_ns()
    mapped = get_vc_manager().map_roi_to_screen(
        roi_x=roi_x,
        roi_y=roi_y,
        origin_x=origin_x,
        origin_y=origin_y,
        scale_x=scale_x,
        scale_y=scale_y,
    )
    return ok_response(mapped, elapsed_ms(start))


@mcp.tool()
async def plan_interaction_strategy(
    objective: str,
    target_app: str | None = None,
) -> dict[str, Any]:
    """Generate an Observe-Think-Act-Verify interaction plan choosing optimal UIA/ROI/native tools."""
    return await _exec_blocking(
        "plan_interaction_strategy",
        policy_core.plan_interaction_strategy,
        objective=objective,
        target_app=target_app,
    )


@mcp.tool()
async def inspect_paint_workspace(
    hwnd: int | None = None,
    refresh: bool = True,
) -> dict[str, Any]:
    """Inspect MS Paint via UIA to map canvas boundaries, tools, native shapes, and color palette."""
    return await _exec_blocking(
        "inspect_paint_workspace",
        creative_core.inspect_paint_workspace,
        hwnd=hwnd,
        refresh=refresh,
    )


@mcp.tool()
async def paint_draw_bugatti(verify_layers: bool = True) -> ToolResult:
    """Execute the full layered Bugatti Chiron drawing workflow in MS Paint with ROI verification."""
    start = now_ns()
    tracker = get_performance_tracker()
    try:
        res = await get_coordinator().run_input_action(
            creative_core.draw_bugatti_chiron_in_paint,
            verify_layers=verify_layers,
            timeout=60.0,
        )
        ms = elapsed_ms(start)
        tracker.record("paint_draw_bugatti", ms, success=True)
        get_observer().mark_activity()

        img_bytes = res.pop("canvas_image_bytes", b"")
        img_fmt = res.pop("canvas_image_format", "jpeg")
        img_mime = res.pop("canvas_image_mime", "image/jpeg")
        meta = ok_response(res, ms)
        content: list[Any] = []
        if img_bytes:
            content.append(Image(data=img_bytes, format=img_fmt).to_image_content(mime_type=img_mime))
        content.append(mcp_types.TextContent(type="text", text=json.dumps(meta)))
        return ToolResult(content=content, structured_content=meta)
    except Exception as exc:
        ms = elapsed_ms(start)
        tracker.record("paint_draw_bugatti", ms, success=False)
        err = error_response(str(exc), ms, error_type=type(exc).__name__)
        return ToolResult(
            content=[mcp_types.TextContent(type="text", text=json.dumps(err))],
            structured_content=err,
            is_error=True,
        )


def main() -> None:
    """Run Octopus Desktop Control MCP server using persistent stdio transport."""
    mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
