"""Observe-Think-Act-Verify policy and task-aware tool selection helper."""

from __future__ import annotations

from typing import Any

from desktop_mcp.core import perception as perc_core
from desktop_mcp.core import window as win_core
from desktop_mcp.core.context import get_visual_context


def plan_interaction_strategy(
    objective: str,
    target_app: str | None = None,
) -> dict[str, Any]:
    """Recommend a minimal-cost, human-like Observe-Think-Act-Verify plan for the current desktop."""
    obj_l = objective.lower().strip()
    active = win_core.get_active_window(refresh=True)
    ctx = get_visual_context()
    ctx.sync_active_window(active)
    proc = (target_app or active.get("process_name") or "").lower()

    is_paint = "mspaint" in proc or "paint" in obj_l or "draw" in obj_l
    is_browser = any(b in proc for b in ("chrome", "msedge", "firefox", "brave")) or "browser" in obj_l or "search" in obj_l
    is_explorer = "explorer" in proc or "folder" in obj_l or "directory" in obj_l
    is_editor = "code" in proc or "vscode" in obj_l or "python file" in obj_l

    if is_paint:
        strategy = {
            "mode": "creative_canvas",
            "preferred_observation": ["detect_interface_regions", "capture_canvas_region", "capture_toolbar_region"],
            "avoid": ["blind full-screen capture polling", "freehand drags for geometric shapes"],
            "steps": [
                {"phase": "OBSERVE", "action": "Call inspect_paint_workspace / detect_interface_regions to map canvas, tools, shapes, and colors via UIA."},
                {"phase": "THINK", "action": "Generate scaled geometric plan (silhouette, windows, wheels, lights, labels) inside canvas bounds."},
                {"phase": "PLAN", "action": "Order operations in layers: outline -> glass -> wheels (Oval) -> details -> fill -> ground & label."},
                {"phase": "ACT", "action": "Select native Paint tools/shapes via UIA controls and execute bounded canvas coordinates."},
                {"phase": "VERIFY", "action": "Call capture_canvas_region + analyze_canvas_state to verify coverage, alignment, and zero flood leaks."},
                {"phase": "CORRECT", "action": "Trigger Ctrl+Z undo and adjust target point if flood-leak or misalignment is detected."},
            ],
        }
    elif is_explorer:
        strategy = {
            "mode": "semantic_desktop_file_ops",
            "preferred_observation": ["get_ui_tree", "find_ui_element", "list_directory", "capture_active_window"],
            "avoid": ["full-screen screenshots for file listing"],
            "steps": [
                {"phase": "OBSERVE", "action": "Check open Explorer window via get_active_window / get_ui_tree or list_directory."},
                {"phase": "THINK", "action": "Choose direct filesystem APIs or Explorer UIA controls + Ctrl+Shift+N shortcut."},
                {"phase": "ACT", "action": "Execute create_directory / Explorer UIA actions."},
                {"phase": "VERIFY", "action": "Verify created folder via list_directory and capture_active_window."},
            ],
        }
    elif is_browser:
        strategy = {
            "mode": "browser_navigation_and_roi",
            "preferred_observation": ["get_active_window", "find_ui_element", "capture_active_window", "capture_changed_regions"],
            "avoid": ["repeated full-screen captures while typing"],
            "steps": [
                {"phase": "OBSERVE", "action": "Verify browser focus via get_active_window / focus_window."},
                {"phase": "ACT", "action": "Use Ctrl+L + keyboard_write + Enter instead of hunting address bar icons."},
                {"phase": "VERIFY", "action": "Wait for title/screen change and inspect via capture_active_window or capture_screen_region."},
            ],
        }
    elif is_editor:
        strategy = {
            "mode": "ide_automation",
            "preferred_observation": ["get_active_window", "list_directory", "read_file", "capture_active_window"],
            "avoid": ["typing long code files blindly when filesystem tools are permitted"],
            "steps": [
                {"phase": "OBSERVE", "action": "Inspect workspace files via list_directory and confirm VS Code focus."},
                {"phase": "ACT", "action": "Create/open the file cleanly in the workspace and bring it into VS Code."},
                {"phase": "VERIFY", "action": "Confirm file contents via read_file and visual display via capture_active_window."},
            ],
        }
    else:
        strategy = {
            "mode": "general_uia_first",
            "preferred_observation": ["get_active_window", "find_ui_element", "capture_active_window", "capture_region_around"],
            "avoid": ["full-screen screenshots when UIA or ROI suffices"],
            "steps": [
                {"phase": "OBSERVE", "action": "Inspect active window & UIA tree before interacting."},
                {"phase": "ACT", "action": "Prefer semantic UIA invoke/set_value or keyboard shortcuts; fall back to ROI-mapped clicks."},
                {"phase": "VERIFY", "action": "Inspect changed region (capture_changed_regions) or read_ui_element."},
            ],
        }

    ctx.record_action("plan_interaction_strategy", {"mode": strategy["mode"], "objective": objective})
    return {
        "objective": objective,
        "active_window": {
            "hwnd": active.get("hwnd", 0),
            "title": active.get("title", ""),
            "process_name": active.get("process_name", ""),
        },
        "visual_context": ctx.snapshot(),
        "strategy": strategy,
    }
