"""Intelligent creative application control (MS Paint workspace discovery, planning, & layered drawing)."""

from __future__ import annotations

import math
import time
from typing import Any

from desktop_mcp.core import keyboard as kb_core
from desktop_mcp.core import mouse as mouse_core
from desktop_mcp.core import perception as perc_core
from desktop_mcp.core import screen as screen_core
from desktop_mcp.core import window as win_core
from desktop_mcp.core.context import get_visual_context
from desktop_mcp.core.ui_inspector import get_ui_engine


def _collect_controls(node: dict[str, Any], out: dict[str, dict[str, Any]]) -> None:
    if not isinstance(node, dict) or not node:
        return
    name = (node.get("name") or "").strip()
    ct = (node.get("control_type") or "").strip()
    rect = node.get("rect") or {}
    if name and int(rect.get("width", 0)) > 0 and int(rect.get("height", 0)) > 0:
        key = name.lower()
        # Prefer ListItem / Button / ToggleButton / RadioButton over Group containers
        if key not in out or ct in ("ListItem", "Button", "ToggleButton", "RadioButton"):
            out[key] = {
                "name": name,
                "element_id": node.get("element_id"),
                "control_type": ct,
                "center_x": int(rect["center_x"]),
                "center_y": int(rect["center_y"]),
                "rect": rect,
            }
    for child in node.get("children") or []:
        _collect_controls(child, out)


def inspect_paint_workspace(hwnd: int | None = None, refresh: bool = True) -> dict[str, Any]:
    """Inspect MS Paint via UIA to map canvas bounds, tools, shapes, and color palette."""
    win = win_core.get_active_window(refresh=True) if hwnd is None else (
        win_core._describe_window(int(hwnd)) or win_core.get_active_window(refresh=True)
    )
    target_hwnd = int(win.get("hwnd") or 0)
    if not target_hwnd:
        raise LookupError("No active MS Paint window found.")

    regions = perc_core.detect_interface_regions(hwnd=target_hwnd, refresh=refresh)
    canvas = regions.get("canvas")
    toolbar = regions.get("toolbar")
    if not canvas:
        raise LookupError("Could not identify Paint canvas bounds.")

    ui_tree = get_ui_engine().get_ui_tree_sync(
        hwnd=target_hwnd, max_depth=9, max_elements=300, refresh=refresh
    )
    controls: dict[str, dict[str, Any]] = {}
    _collect_controls(ui_tree.get("tree") or {}, controls)

    tools_map = {
        k: controls[k]
        for k in ("pencil", "fill", "text", "eraser", "color picker", "magnifier", "brushes")
        if k in controls
    }
    shapes_map = {
        k: controls[k]
        for k in ("line", "curve", "oval", "rectangle", "rounded rectangle", "polygon", "triangle")
        if k in controls
    }
    colors_map = {
        k: controls[k]
        for k in (
            "black", "gray", "dark red", "red", "orange", "yellow", "green",
            "turquoise", "indigo", "purple", "white", "light gray", "brown",
            "rose", "gold", "light yellow", "lime", "light turquoise", "blue-gray", "lavender",
        )
        if k in controls
    }

    safe_commit_point = {
        "x": canvas["left"] + 14,
        "y": canvas["top"] + 14,
    }
    ctx = get_visual_context()
    ctx.sync_active_window(win)
    ctx.set_interface_regions(
        hwnd=target_hwnd,
        toolbar_bounds=toolbar,
        canvas_bounds=canvas,
        regions=regions.get("regions"),
    )

    return {
        "hwnd": target_hwnd,
        "title": win.get("title", ""),
        "canvas": canvas,
        "toolbar": toolbar,
        "safe_commit_point": safe_commit_point,
        "tools": tools_map,
        "shapes": shapes_map,
        "colors": colors_map,
        "control_count": len(controls),
    }


def _select_control(controls: dict[str, dict[str, Any]], name: str, category: str) -> dict[str, Any]:
    key = name.lower().strip()
    if key not in controls:
        raise LookupError(f"Paint {category} '{name}' not found in UIA controls: {sorted(controls)}")
    ctrl = controls[key]
    mouse_core.mouse_click(ctrl["center_x"], ctrl["center_y"], button="left", clicks=1, duration=0.04)
    time.sleep(0.03)
    return ctrl


def build_bugatti_chiron_plan(canvas: dict[str, int]) -> dict[str, Any]:
    """Generate a scaled, layered geometric drawing plan for a Bugatti Chiron inside canvas bounds."""
    cw = canvas["width"]
    ch = canvas["height"]
    # Use centered 74% width x 58% height drawing box with clean margins
    box_w = min(int(cw * 0.74), int(ch * 1.9))
    box_h = int(box_w * 0.36)
    ox = canvas["left"] + (cw - box_w) // 2
    oy = canvas["top"] + int((ch - box_h) * 0.56)

    def pt(nx: float, ny: float) -> tuple[int, int]:
        return (int(round(ox + nx * box_w)), int(round(oy + ny * box_h)))

    # 1. Closed outer silhouette (watertight for flood-fill)
    silhouette_norm = [
        (0.045, 0.76),  # rear bottom diffuser
        (0.120, 0.77),  # before rear arch
        (0.138, 0.54),  # rear arch rise
        (0.175, 0.45),
        (0.249, 0.45),
        (0.286, 0.54),
        (0.304, 0.77),  # after rear arch
        (0.708, 0.77),  # side skirt
        (0.726, 0.54),  # front arch rise
        (0.763, 0.45),
        (0.837, 0.45),
        (0.874, 0.54),
        (0.892, 0.77),  # after front arch
        (0.975, 0.75),  # front splitter
        (0.995, 0.66),  # nose lower
        (0.980, 0.52),  # nose tip
        (0.885, 0.39),  # hood edge
        (0.770, 0.32),  # windshield base
        (0.605, 0.08),  # A-pillar top
        (0.490, 0.05),  # roof apex
        (0.365, 0.09),  # rear deck start
        (0.230, 0.22),  # fastback slope
        (0.115, 0.30),  # rear deck
        (0.055, 0.34),  # tail deck
        (0.032, 0.31),  # active rear wing tip
        (0.028, 0.38),  # rear wing back
        (0.052, 0.46),  # rear fascia top
        (0.045, 0.76),  # close loop
    ]
    silhouette_pts = [pt(x, y) for x, y in silhouette_norm]

    # 2. Iconic Bugatti C-line (touches roof at top & rocker at bottom)
    c_line_norm = [
        (0.585, 0.072),
        (0.445, 0.11),
        (0.365, 0.20),
        (0.335, 0.37),
        (0.345, 0.56),
        (0.400, 0.69),
        (0.500, 0.745),
        (0.708, 0.772),
    ]
    c_line_pts = [pt(x, y) for x, y in c_line_norm]

    # 3. Side window (closed loop inside C-curve)
    window_norm = [
        (0.578, 0.135),
        (0.460, 0.135),
        (0.388, 0.225),
        (0.365, 0.345),
        (0.625, 0.345),
        (0.710, 0.315),
        (0.578, 0.135),
    ]
    window_pts = [pt(x, y) for x, y in window_norm]

    # Quarter window divider & side mirror
    pillar_line = (pt(0.470, 0.133), pt(0.460, 0.347))
    mirror_box = (pt(0.680, 0.305), pt(0.715, 0.355))

    # 4. Wheels (cx, cy, outer_r, mid_r, inner_r)
    rear_cx, rear_cy = pt(0.212, 0.76)
    front_cx, front_cy = pt(0.800, 0.76)
    outer_r = int(round(0.062 * box_w))
    rim_r = int(round(0.038 * box_w))
    hub_r = int(round(0.012 * box_w))

    def wheel_spec(cx: int, cy: int) -> dict[str, Any]:
        spokes = []
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            x1 = int(round(cx + hub_r * math.cos(rad)))
            y1 = int(round(cy + hub_r * math.sin(rad)))
            x2 = int(round(cx + (rim_r - 2) * math.cos(rad)))
            y2 = int(round(cy + (rim_r - 2) * math.sin(rad)))
            spokes.append(((x1, y1), (x2, y2)))
        return {
            "center": (cx, cy),
            "tire_rect": (cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r),
            "rim_rect": (cx - rim_r, cy - rim_r, cx + rim_r, cy + rim_r),
            "hub_rect": (cx - hub_r, cy - hub_r, cx + hub_r, cy + hub_r),
            "spokes": spokes,
        }

    rear_wheel = wheel_spec(rear_cx, rear_cy)
    front_wheel = wheel_spec(front_cx, front_cy)

    # 5. Mechanical details (door seam, intake scoop slats, front splitter accent)
    door_seam = [pt(0.415, 0.37), pt(0.425, 0.60), pt(0.485, 0.70)]
    intake_lines = [
        (pt(0.352, 0.45), pt(0.390, 0.45)),
        (pt(0.358, 0.51), pt(0.396, 0.51)),
    ]
    grille_box = (pt(0.925, 0.63), pt(0.974, 0.71))

    # 6. Headlight & Taillight (closed rectangles)
    headlight_box = (pt(0.910, 0.50), pt(0.960, 0.55))
    taillight_box = (pt(0.054, 0.47), pt(0.098, 0.51))

    # 7. Ground line & title position
    ground_y = rear_cy + outer_r
    ground_line = ((ox - int(0.04 * box_w), ground_y), (ox + box_w + int(0.04 * box_w), ground_y))
    shadow_line = ((ox + int(0.04 * box_w), ground_y + 8), (ox + box_w - int(0.02 * box_w), ground_y + 8))
    label_x, label_y = pt(0.39, -0.28)
    label_pos = (label_x, max(canvas["top"] + 115, label_y))

    # Fill sample points inside watertight regions
    fill_targets = [
        {"name": "rear_body", "color": "indigo", "point": pt(0.22, 0.33)},
        {"name": "front_body", "color": "turquoise", "point": pt(0.58, 0.48)},
        {"name": "side_window", "color": "blue-gray", "point": pt(0.53, 0.24)},
        {"name": "quarter_window", "color": "blue-gray", "point": pt(0.43, 0.24)},
        {"name": "rear_tire", "color": "gray", "point": (rear_cx, rear_cy - (outer_r + rim_r) // 2)},
        {"name": "front_tire", "color": "gray", "point": (front_cx, front_cy - (outer_r + rim_r) // 2)},
        {"name": "rear_rim", "color": "light gray", "point": (rear_cx, rear_cy - (rim_r + hub_r) // 2)},
        {"name": "front_rim", "color": "light gray", "point": (front_cx, front_cy - (rim_r + hub_r) // 2)},
        {"name": "headlight", "color": "light yellow", "point": pt(0.935, 0.525)},
        {"name": "taillight", "color": "red", "point": pt(0.076, 0.49)},
        {"name": "front_intake", "color": "gray", "point": pt(0.950, 0.67)},
    ]

    return {
        "drawing_bounds": {"left": ox, "top": oy, "width": box_w, "height": box_h},
        "layers": {
            "1_main_body_silhouette": {"silhouette": silhouette_pts, "c_line": c_line_pts},
            "2_windows_and_glass": {"window": window_pts, "pillar": pillar_line, "mirror_box": mirror_box},
            "3_wheels_and_tires": {"rear_wheel": rear_wheel, "front_wheel": front_wheel},
            "4_mechanical_details": {"door_seam": door_seam, "intake_lines": intake_lines, "grille_box": grille_box},
            "5_lights": {"headlight_box": headlight_box, "taillight_box": taillight_box},
            "6_paint_and_shading": {"fill_targets": fill_targets},
            "7_ground_and_label": {"ground_line": ground_line, "shadow_line": shadow_line, "label_pos": label_pos, "label_text": "BUGATTI CHIRON"},
        },
    }


def _draw_polyline_with_line_tool(pts: list[tuple[int, int]], commit_pt: dict[str, int]) -> None:
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        mouse_core.mouse_drag(x1, y1, x2, y2, duration=0.03, button="left")
        mouse_core.mouse_click(commit_pt["x"], commit_pt["y"], button="left", clicks=1, duration=0.02)


def draw_bugatti_chiron_in_paint(verify_layers: bool = True) -> dict[str, Any]:
    """Execute the full Observe -> Plan -> Act (native shapes) -> Verify -> Refine Bugatti workflow."""
    ctx = get_visual_context()
    ws = inspect_paint_workspace(refresh=True)
    canvas = ws["canvas"]
    tools = ws["tools"]
    shapes = ws["shapes"]
    colors = ws["colors"]
    commit_pt = ws["safe_commit_point"]

    plan = build_bugatti_chiron_plan(canvas)
    layers = plan["layers"]
    executed_layers: list[str] = []
    verifications: list[dict[str, Any]] = []
    recoveries: list[str] = []

    # Layer 1: Main Body Silhouette & C-line using native Line tool + Black
    _select_control(colors, "black", "color")
    _select_control(shapes, "line", "shape")
    ctx.set_tool_state(selected_tool="line", foreground_color="black")
    _draw_polyline_with_line_tool(layers["1_main_body_silhouette"]["silhouette"], commit_pt)
    _draw_polyline_with_line_tool(layers["1_main_body_silhouette"]["c_line"], commit_pt)
    executed_layers.append("1_main_body_silhouette")

    # Layer 2: Windows, Pillar & Mirror
    _draw_polyline_with_line_tool(layers["2_windows_and_glass"]["window"], commit_pt)
    p1, p2 = layers["2_windows_and_glass"]["pillar"]
    _draw_polyline_with_line_tool([p1, p2], commit_pt)
    _select_control(shapes, "rounded rectangle" if "rounded rectangle" in shapes else "rectangle", "shape")
    mx1, my1 = layers["2_windows_and_glass"]["mirror_box"][0]
    mx2, my2 = layers["2_windows_and_glass"]["mirror_box"][1]
    mouse_core.mouse_drag(mx1, my1, mx2, my2, duration=0.04, button="left")
    mouse_core.mouse_click(commit_pt["x"], commit_pt["y"], button="left", clicks=1, duration=0.02)
    executed_layers.append("2_windows_and_glass")

    # Layer 3: Wheels & Tires using native Oval tool + Line tool for spokes
    _select_control(shapes, "oval", "shape")
    ctx.set_tool_state(selected_tool="oval")
    for wkey in ("rear_wheel", "front_wheel"):
        wheel = layers["3_wheels_and_tires"][wkey]
        for rkey in ("tire_rect", "rim_rect", "hub_rect"):
            x1, y1, x2, y2 = wheel[rkey]
            mouse_core.mouse_drag(x1, y1, x2, y2, duration=0.05, button="left")
            mouse_core.mouse_click(commit_pt["x"], commit_pt["y"], button="left", clicks=1, duration=0.02)

    _select_control(shapes, "line", "shape")
    for wkey in ("rear_wheel", "front_wheel"):
        for (sx1, sy1), (sx2, sy2) in layers["3_wheels_and_tires"][wkey]["spokes"]:
            mouse_core.mouse_drag(sx1, sy1, sx2, sy2, duration=0.03, button="left")
            mouse_core.mouse_click(commit_pt["x"], commit_pt["y"], button="left", clicks=1, duration=0.02)
    executed_layers.append("3_wheels_and_tires")

    # Layer 4: Mechanical Details
    _draw_polyline_with_line_tool(layers["4_mechanical_details"]["door_seam"], commit_pt)
    for (ix1, iy1), (ix2, iy2) in layers["4_mechanical_details"]["intake_lines"]:
        mouse_core.mouse_drag(ix1, iy1, ix2, iy2, duration=0.03, button="left")
        mouse_core.mouse_click(commit_pt["x"], commit_pt["y"], button="left", clicks=1, duration=0.02)
    _select_control(shapes, "rectangle", "shape")
    gx1, gy1 = layers["4_mechanical_details"]["grille_box"][0]
    gx2, gy2 = layers["4_mechanical_details"]["grille_box"][1]
    mouse_core.mouse_drag(gx1, gy1, gx2, gy2, duration=0.04, button="left")
    mouse_core.mouse_click(commit_pt["x"], commit_pt["y"], button="left", clicks=1, duration=0.02)
    executed_layers.append("4_mechanical_details")

    # Layer 5: Headlight & Taillight using native Rectangle
    for lkey in ("headlight_box", "taillight_box"):
        lx1, ly1 = layers["5_lights"][lkey][0]
        lx2, ly2 = layers["5_lights"][lkey][1]
        mouse_core.mouse_drag(lx1, ly1, lx2, ly2, duration=0.04, button="left")
        mouse_core.mouse_click(commit_pt["x"], commit_pt["y"], button="left", clicks=1, duration=0.02)
    executed_layers.append("5_lights")

    if verify_layers:
        mid_check = perc_core.analyze_canvas_state(canvas_region=canvas)
        verifications.append({"stage": "post_linework", **mid_check})

    # Layer 6: Color Fill with native Fill tool + Flood-Leak Recovery
    _select_control(tools, "fill", "tool")
    ctx.set_tool_state(selected_tool="fill")
    for target in layers["6_paint_and_shading"]["fill_targets"]:
        cname = target["color"]
        if cname not in colors:
            continue
        _select_control(colors, cname, "color")
        ctx.set_tool_state(foreground_color=cname)
        fx, fy = target["point"]
        mouse_core.mouse_click(fx, fy, button="left", clicks=1, duration=0.03)
        time.sleep(0.03)
        if verify_layers and target["name"] in ("rear_body", "front_body"):
            chk = perc_core.analyze_canvas_state(canvas_region=canvas)
            if chk["potential_flood_leak"]:
                kb_core.keyboard_hotkey(["ctrl", "z"])
                time.sleep(0.05)
                recoveries.append(f"Undid flood leak on '{target['name']}'")

    executed_layers.append("6_paint_and_shading")

    # Layer 7: Ground Line & Label
    _select_control(colors, "black", "color")
    _select_control(shapes, "line", "shape")
    for gkey in ("ground_line", "shadow_line"):
        p1, p2 = layers["7_ground_and_label"][gkey]
        mouse_core.mouse_drag(p1[0], p1[1], p2[0], p2[1], duration=0.04, button="left")
        mouse_core.mouse_click(commit_pt["x"], commit_pt["y"], button="left", clicks=1, duration=0.02)

    if "text" in tools:
        _select_control(colors, "indigo" if "indigo" in colors else "black", "color")
        _select_control(tools, "text", "tool")
        lx, ly = layers["7_ground_and_label"]["label_pos"]
        mouse_core.mouse_click(lx, ly, button="left", clicks=1, duration=0.05)
        time.sleep(0.45)
        kb_core.keyboard_write(layers["7_ground_and_label"]["label_text"])
        time.sleep(0.1)
        mouse_core.mouse_click(commit_pt["x"], commit_pt["y"] + 120, button="left", clicks=1, duration=0.03)
    executed_layers.append("7_ground_and_label")

    final_analysis = perc_core.analyze_canvas_state(canvas_region=canvas)
    verifications.append({"stage": "final", **final_analysis})
    canvas_shot = screen_core.capture_canvas_region(hwnd=ws["hwnd"], refresh=False, image_format="jpeg", quality=85)

    ctx.record_action(
        "paint_draw_bugatti",
        {"layers": len(executed_layers), "recoveries": recoveries, "ink_coverage": final_analysis["ink_coverage_ratio"]},
        progress_note="Completed layered Bugatti Chiron in MS Paint with ROI verification",
    )

    return {
        "hwnd": ws["hwnd"],
        "planned_bounds": plan["drawing_bounds"],
        "executed_layers": executed_layers,
        "recoveries": recoveries,
        "verifications": verifications,
        "canvas_capture": {k: v for k, v in canvas_shot.items() if k != "data"},
        "canvas_image_bytes": canvas_shot["data"],
        "canvas_image_format": canvas_shot["format"],
        "canvas_image_mime": canvas_shot["mime_type"],
    }
