"""End-to-end FastMCP server tool discovery and invocation tests."""

import pytest
from fastmcp.client import Client

from desktop_mcp.server import mcp


@pytest.mark.asyncio
async def test_mcp_tool_discovery_and_core_calls():
    async with Client(mcp) as client:
        tools = await client.list_tools()
        names = {t.name for t in tools}
        expected = {
            "get_screen_info",
            "capture_screen",
            "capture_screen_region",
            "capture_active_window",
            "capture_element",
            "capture_region_around",
            "capture_toolbar_region",
            "capture_canvas_region",
            "capture_changed_regions",
            "detect_interface_regions",
            "read_text_in_region",
            "get_visual_context",
            "map_roi_coordinates",
            "plan_interaction_strategy",
            "inspect_paint_workspace",
            "paint_draw_bugatti",
            "get_active_window",
            "get_open_windows",
            "mouse_move",
            "mouse_click",
            "mouse_double_click",
            "mouse_drag",
            "mouse_scroll",
            "get_mouse_position",
            "keyboard_type",
            "keyboard_press",
            "keyboard_hotkey",
            "keyboard_write",
            "keyboard_release_all",
            "get_ui_tree",
            "find_ui_element",
            "click_ui_element",
            "read_ui_element",
            "set_ui_element_value",
            "open_application",
            "close_application",
            "get_running_processes",
            "get_process_info",
            "get_system_info",
            "get_cpu_usage",
            "get_memory_usage",
            "get_gpu_usage",
            "get_disk_usage",
            "get_network_usage",
            "list_directory",
            "read_file",
            "create_directory",
            "move_file",
            "copy_file",
            "delete_file",
            "run_powershell",
            "run_cmd",
            "start_observation",
            "stop_observation",
            "get_desktop_state",
            "get_observation_events",
            "emergency_stop",
            "reset_emergency_stop",
            "health_check",
        }
        assert expected.issubset(names)

        health = await client.call_tool("health_check", {})
        assert health.structured_content["ok"] is True
        assert health.structured_content["status"] == "healthy"

        scr = await client.call_tool("capture_screen", {"image_format": "jpeg", "max_width": 640})
        assert scr.structured_content["ok"] is True
        assert scr.content[0].type == "image"
        assert "coordinate_transform" in scr.structured_content

        roi = await client.call_tool(
            "capture_screen_region",
            {"x": 200, "y": 150, "width": 400, "height": 300, "image_format": "jpeg"},
        )
        assert roi.structured_content["ok"] is True
        assert roi.structured_content["width"] == 400
        assert roi.structured_content["height"] == 300

        mapped = await client.call_tool("map_roi_coordinates", {"roi_x": 100, "roi_y": 50})
        assert mapped.structured_content["ok"] is True
        assert mapped.structured_content["screen_x"] == 300
        assert mapped.structured_content["screen_y"] == 200

        vc = await client.call_tool("get_visual_context", {})
        assert vc.structured_content["ok"] is True
        assert vc.structured_content["roi_captures"] >= 1

        strat = await client.call_tool(
            "plan_interaction_strategy",
            {"objective": "Draw a Bugatti Chiron", "target_app": "mspaint.exe"},
        )
        assert strat.structured_content["ok"] is True
        assert strat.structured_content["strategy"]["mode"] == "creative_canvas"

        sys_res = await client.call_tool("get_system_info", {})
        assert sys_res.structured_content["ok"] is True

        # Verify emergency stop blocks input and reset restores it
        stop_res = await client.call_tool("emergency_stop", {"reason": "test stop"})
        assert stop_res.structured_content["stopped"] is True

        blocked = await client.call_tool("mouse_move", {"x": 100, "y": 100})
        assert blocked.structured_content["ok"] is False
        assert blocked.structured_content["error_type"] == "EmergencyStopError"

        reset_res = await client.call_tool("reset_emergency_stop", {})
        assert reset_res.structured_content["stopped"] is False
