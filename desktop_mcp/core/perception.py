"""Combined visual perception: UIA region discovery, OCR fallback, and canvas pixel analysis."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from desktop_mcp.core import screen as screen_core
from desktop_mcp.core import window as win_core
from desktop_mcp.core.context import get_visual_context
from desktop_mcp.core.ui_inspector import get_ui_engine


def _flatten_nodes(node: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(node, dict) or not node:
        return out
    out.append(node)
    for child in node.get("children") or []:
        out.extend(_flatten_nodes(child))
    return out


def detect_interface_regions(
    hwnd: int | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Identify toolbar, canvas, sidebar, and status regions via UIA with geometric fallbacks."""
    ctx = get_visual_context()
    win = win_core.get_active_window(refresh=refresh) if hwnd is None else (
        win_core._describe_window(int(hwnd)) or win_core.get_active_window(refresh=True)
    )
    target_hwnd = int(win.get("hwnd") or 0)
    if not target_hwnd:
        raise LookupError("No valid window found for interface region detection.")

    ctx.sync_active_window(win)
    snap = ctx.snapshot()
    if not refresh and snap.get("active_hwnd") == target_hwnd and snap.get("interface_regions"):
        return {
            "hwnd": target_hwnd,
            "title": win.get("title", ""),
            "process_name": win.get("process_name", ""),
            "cache_hit": True,
            "toolbar": snap.get("toolbar_bounds") or None,
            "canvas": snap.get("canvas_bounds") or None,
            "regions": snap["interface_regions"],
        }

    pos = win["position"]
    dims = win["dimensions"]
    win_left = int(pos["left"])
    win_top = int(pos["top"])
    win_w = max(200, int(dims["width"]))
    win_h = max(150, int(dims["height"]))

    # Try UIA inspection first (semantic bounds without taking a screenshot)
    nodes: list[dict[str, Any]] = []
    try:
        ui_res = get_ui_engine().get_ui_tree_sync(
            hwnd=target_hwnd, max_depth=7, max_elements=250, refresh=refresh
        )
        nodes = _flatten_nodes(ui_res.get("tree") or {})
    except Exception:
        nodes = []

    toolbar_rect: dict[str, int] | None = None
    canvas_rect: dict[str, int] | None = None
    regions: dict[str, dict[str, int]] = {}

    for node in nodes:
        name = (node.get("name") or "").lower()
        aid = (node.get("automation_id") or "").lower()
        ct = (node.get("control_type") or "").lower()
        rect = node.get("rect") or {}
        rw = int(rect.get("width", 0))
        rh = int(rect.get("height", 0))
        if rw <= 0 or rh <= 0:
            continue

        # Detect canvas (MS Paint / drawing / document client area)
        if (
            "canvas" in name
            or aid == "image"
            or (aid == "scrollviewer" and rw > win_w * 0.45 and rh > win_h * 0.45)
        ):
            cand = {
                "left": int(rect["left"]),
                "top": int(rect["top"]),
                "width": rw,
                "height": rh,
            }
            # Prefer the innermost specific canvas ("Using ... on Canvas" / aid=="image")
            if "canvas" in name or aid == "image" or canvas_rect is None:
                canvas_rect = cand
                regions["canvas"] = cand

        # Detect toolbar / ribbon landmark
        if (
            "ribbon" in name
            or "toolbar" in name
            or "landmarktarget" in (node.get("class_name") or "").lower()
            or (ct in ("group", "pane", "toolbar") and 60 <= rh <= 220 and rw > win_w * 0.5 and int(rect["top"]) <= win_top + 120)
        ):
            cand = {
                "left": int(rect["left"]),
                "top": int(rect["top"]),
                "width": rw,
                "height": rh,
            }
            if toolbar_rect is None or rw > toolbar_rect["width"]:
                toolbar_rect = cand
                regions["toolbar"] = cand

        for group_key in ("tools", "shapes", "colors", "brushes", "selection", "image"):
            if name == group_key and ct == "group":
                regions[f"paint_{group_key}"] = {
                    "left": int(rect["left"]),
                    "top": int(rect["top"]),
                    "width": rw,
                    "height": rh,
                }

    # Geometric fallbacks when an app doesn't expose UIA landmarks
    if toolbar_rect is None:
        tb_h = min(175, max(80, int(win_h * 0.16)))
        toolbar_rect = screen_core.clamp_box_to_virtual_screen(
            win_left, win_top + 28, win_w, tb_h
        )
        regions["toolbar"] = toolbar_rect

    if canvas_rect is None:
        cv_top = toolbar_rect["top"] + toolbar_rect["height"]
        cv_h = max(100, (win_top + win_h - 36) - cv_top)
        canvas_rect = screen_core.clamp_box_to_virtual_screen(
            win_left + 8, cv_top, max(100, win_w - 16), cv_h
        )
        regions["canvas"] = canvas_rect

    ctx.set_interface_regions(
        hwnd=target_hwnd,
        toolbar_bounds=toolbar_rect,
        canvas_bounds=canvas_rect,
        regions=regions,
    )
    return {
        "hwnd": target_hwnd,
        "title": win.get("title", ""),
        "process_name": win.get("process_name", ""),
        "cache_hit": False,
        "toolbar": toolbar_rect,
        "canvas": canvas_rect,
        "regions": regions,
    }


def _run_windows_ocr(png_bytes: bytes, origin_x: int, origin_y: int) -> dict[str, Any]:
    """Run Windows 10/11 built-in Windows.Media.Ocr on PNG bytes and map words to desktop coords."""
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp.write(png_bytes)
        tmp_path = tmp.name

    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]

function Await($op, $type) {{
    $m = $asTaskGeneric.MakeGenericMethod($type)
    $t = $m.Invoke($null, @($op))
    $t.Wait()
    return $t.Result
}}

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{tmp_path.replace("'", "''")}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

$wordsOut = @()
foreach ($line in $res.Lines) {{
    foreach ($w in $line.Words) {{
        $r = $w.BoundingRect
        $wordsOut += [PSCustomObject]@{{
            text = $w.Text
            x = [int][Math]::Round($r.X)
            y = [int][Math]::Round($r.Y)
            width = [int][Math]::Round($r.Width)
            height = [int][Math]::Round($r.Height)
        }}
    }}
}}
[PSCustomObject]@{{ text = $res.Text; words = $wordsOut }} | ConvertTo-Json -Compress -Depth 4
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=10.0,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {"text": "", "words": [], "ocr_error": proc.stderr.strip()}
        data = json.loads(proc.stdout.strip())
        words = data.get("words") or []
        if isinstance(words, dict):
            words = [words]
        mapped_words: list[dict[str, Any]] = []
        for w in words:
            rx = int(w.get("x", 0))
            ry = int(w.get("y", 0))
            rw = int(w.get("width", 0))
            rh = int(w.get("height", 0))
            mapped_words.append(
                {
                    "text": w.get("text", ""),
                    "roi_rect": {"left": rx, "top": ry, "width": rw, "height": rh},
                    "screen_rect": {"left": origin_x + rx, "top": origin_y + ry, "width": rw, "height": rh},
                    "center_screen": {"x": origin_x + rx + rw // 2, "y": origin_y + ry + rh // 2},
                }
            )
        return {"text": data.get("text", ""), "words": mapped_words}
    finally:
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except Exception:
            pass


def read_text_in_region(
    x: int,
    y: int,
    width: int,
    height: int,
    prefer_uia: bool = True,
) -> dict[str, Any]:
    """Read text inside a desktop ROI using UIA first, falling back to Windows OCR."""
    box = screen_core.clamp_box_to_virtual_screen(x, y, width, height)
    r_left, r_top = box["left"], box["top"]
    r_right, r_bottom = r_left + box["width"], r_top + box["height"]

    if prefer_uia:
        try:
            ui_tree = get_ui_engine().get_ui_tree_sync(max_depth=8, max_elements=250, refresh=False)
            nodes = _flatten_nodes(ui_tree.get("tree") or {})
            uia_items: list[dict[str, Any]] = []
            for node in nodes:
                name = (node.get("name") or "").strip()
                if not name:
                    continue
                rect = node.get("rect") or {}
                cx, cy = int(rect.get("center_x", -1)), int(rect.get("center_y", -1))
                if r_left <= cx <= r_right and r_top <= cy <= r_bottom:
                    uia_items.append(
                        {
                            "text": name,
                            "element_id": node.get("element_id"),
                            "control_type": node.get("control_type"),
                            "screen_rect": rect,
                            "center_screen": {"x": cx, "y": cy},
                        }
                    )
            if uia_items:
                return {
                    "method": "uia",
                    "region": box,
                    "text": " ".join(item["text"] for item in uia_items),
                    "items": uia_items,
                }
        except Exception:
            pass

    shot = screen_core.capture_screen_region(
        box["left"], box["top"], box["width"], box["height"], image_format="png"
    )
    ocr = _run_windows_ocr(shot["data"], box["left"], box["top"])
    return {
        "method": "windows_ocr",
        "region": box,
        "text": ocr.get("text", ""),
        "items": ocr.get("words", []),
        **({"ocr_error": ocr["ocr_error"]} if ocr.get("ocr_error") else {}),
    }


def analyze_canvas_state(
    canvas_region: dict[str, int] | None = None,
    bg_threshold: int = 242,
) -> dict[str, Any]:
    """Lightweight numpy inspection of a canvas ROI (ink coverage, drawing bounds, flood-leak check)."""
    if canvas_region is None:
        regions = detect_interface_regions(refresh=False)
        canvas_region = regions.get("canvas")
    if not canvas_region:
        raise LookupError("No canvas region available to analyze.")

    rgb, box = screen_core.grab_rgb_array(region=canvas_region)
    # Identify non-white / drawn pixels
    is_drawn = (rgb[:, :, 0] < bg_threshold) | (rgb[:, :, 1] < bg_threshold) | (rgb[:, :, 2] < bg_threshold)
    total_px = int(rgb.shape[0] * rgb.shape[1])
    drawn_px = int(is_drawn.sum())
    coverage = round((drawn_px / float(total_px)) if total_px > 0 else 0.0, 4)

    # Check outer 4-pixel border to detect accidental flood-fill leaks onto background
    border_mask = np.zeros_like(is_drawn)
    border_mask[:4, :] = True
    border_mask[-4:, :] = True
    border_mask[:, :4] = True
    border_mask[:, -4:] = True
    border_drawn_ratio = round(float((is_drawn & border_mask).sum()) / max(1, int(border_mask.sum())), 4)

    drawing_bounds: dict[str, int] | None = None
    if drawn_px > 0:
        ys, xs = np.where(is_drawn)
        min_x, max_x = int(xs.min()), int(xs.max())
        min_y, max_y = int(ys.min()), int(ys.max())
        drawing_bounds = {
            "left": box["left"] + min_x,
            "top": box["top"] + min_y,
            "width": max_x - min_x + 1,
            "height": max_y - min_y + 1,
            "local_left": min_x,
            "local_top": min_y,
        }

    # Estimate number of distinct quantized color buckets inside drawn region
    distinct_colors = 0
    if drawn_px > 0:
        drawn_rgb = rgb[is_drawn]
        quantized = (drawn_rgb // 32).astype(np.uint8)
        distinct_colors = int(len(np.unique(quantized.view([("", np.uint8)] * 3))))

    return {
        "canvas_region": box,
        "total_pixels": total_px,
        "drawn_pixels": drawn_px,
        "ink_coverage_ratio": coverage,
        "border_drawn_ratio": border_drawn_ratio,
        "potential_flood_leak": border_drawn_ratio > 0.35,
        "distinct_color_buckets": distinct_colors,
        "drawing_bounds": drawing_bounds,
    }
