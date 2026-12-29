"""Latency & throughput benchmark for Octopus Desktop Control MCP.

Measures both local core execution time and end-to-end MCP stdio round-trip
latency across repeated iterations, reporting avg, median, P95, max, and success %.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from fastmcp.client import Client, PythonStdioTransport

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from desktop_mcp.core import mouse as mouse_core
from desktop_mcp.core import screen as screen_core
from desktop_mcp.core import system as sys_core
from desktop_mcp.core import window as win_core
from desktop_mcp.core.ui_inspector import get_ui_engine
from desktop_mcp.utils.performance import elapsed_ms, now_ns


def _stats(samples: list[float], total_attempts: int) -> dict[str, Any]:
    if not samples:
        return {
            "attempts": total_attempts,
            "success_pct": 0.0,
            "avg_ms": 0.0,
            "median_ms": 0.0,
            "p95_ms": 0.0,
            "max_ms": 0.0,
        }
    ordered = sorted(samples)
    n = len(ordered)
    mid = n // 2
    median = ordered[mid] if n % 2 == 1 else (ordered[mid - 1] + ordered[mid]) / 2.0
    p95_idx = min(n - 1, int(0.95 * (n - 1)))
    return {
        "attempts": total_attempts,
        "success_pct": round((n / total_attempts) * 100.0, 2),
        "avg_ms": round(sum(ordered) / n, 3),
        "median_ms": round(median, 3),
        "p95_ms": round(ordered[p95_idx], 3),
        "max_ms": round(ordered[-1], 3),
    }


def _spawn_safe_target_window() -> subprocess.Popen[str]:
    """Launch a minimal benign PySide6 target window for safe click/type/UI benchmarks."""
    script = (
        "import sys\n"
        "from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLineEdit, QPushButton\n"
        "app = QApplication(sys.argv)\n"
        "w = QWidget()\n"
        "w.setWindowTitle('OctopusBenchmarkTarget')\n"
        "w.resize(360, 160)\n"
        "layout = QVBoxLayout(w)\n"
        "inp = QLineEdit()\n"
        "inp.setObjectName('bench_input')\n"
        "btn = QPushButton('BenchBtn')\n"
        "btn.setObjectName('bench_btn')\n"
        "layout.addWidget(inp)\n"
        "layout.addWidget(btn)\n"
        "w.show()\n"
        "print('READY', flush=True)\n"
        "app.exec()\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    assert proc.stdout is not None
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if "READY" in line:
            break
    time.sleep(0.2)
    return proc


async def run_benchmarks(iterations: int = 20) -> dict[str, Any]:
    results: dict[str, Any] = {"iterations": iterations, "local": {}, "mcp_stdio": {}}

    target_proc = _spawn_safe_target_window()
    orig_pos = mouse_core.get_mouse_position()
    try:
        win_info = win_core.focus_window(title_contains="OctopusBenchmarkTarget")
        target_hwnd = int(win_info["hwnd"])
        pos = win_info["position"]
        click_x = pos["left"] + 180
        click_y = pos["top"] + 90

        # ---------------------------------------------------------------------
        # 1. Local Core Execution Benchmarks
        # ---------------------------------------------------------------------
        cap_times, enc_times, scr_total, full_bytes = [], [], [], []
        for _ in range(iterations):
            t0 = now_ns()
            res = screen_core.capture_screen(image_format="jpeg", quality=80, max_width=1280)
            scr_total.append(elapsed_ms(t0))
            cap_times.append(res["capture_ms"])
            enc_times.append(res["encode_ms"])
            full_bytes.append(res["bytes_size"])
        results["local"]["screenshot_capture_ms"] = _stats(cap_times, iterations)
        results["local"]["screenshot_encode_ms"] = _stats(enc_times, iterations)
        results["local"]["screenshot_total_ms"] = _stats(scr_total, iterations)
        results["local"]["fullscreen_avg_bytes"] = int(sum(full_bytes) / len(full_bytes))

        # ROI capture (400x300) vs Full Screen comparison
        roi_cap, roi_enc, roi_total, roi_bytes = [], [], [], []
        for _ in range(iterations):
            t0 = now_ns()
            res = screen_core.capture_screen_region(
                pos["left"], pos["top"], 360, 160, image_format="jpeg", quality=80
            )
            roi_total.append(elapsed_ms(t0))
            roi_cap.append(res["capture_ms"])
            roi_enc.append(res["encode_ms"])
            roi_bytes.append(res["bytes_size"])
        results["local"]["roi_capture_ms"] = _stats(roi_cap, iterations)
        results["local"]["roi_encode_ms"] = _stats(roi_enc, iterations)
        results["local"]["roi_total_ms"] = _stats(roi_total, iterations)
        results["local"]["roi_avg_bytes"] = int(sum(roi_bytes) / len(roi_bytes))

        avg_full_b = max(1, results["local"]["fullscreen_avg_bytes"])
        avg_roi_b = results["local"]["roi_avg_bytes"]
        avg_full_ms = max(0.001, results["local"]["screenshot_total_ms"]["avg_ms"])
        avg_roi_ms = results["local"]["roi_total_ms"]["avg_ms"]
        results["local"]["roi_vs_fullscreen_comparison"] = {
            "bandwidth_reduction_pct": round((1.0 - (avg_roi_b / float(avg_full_b))) * 100.0, 2),
            "latency_speedup_x": round(avg_full_ms / max(0.001, avg_roi_ms), 2),
        }

        diff_times = []
        screen_core.reset_change_baseline()
        screen_core.compute_changed_regions(monitor=1)
        for _ in range(iterations):
            t0 = now_ns()
            screen_core.compute_changed_regions(monitor=1)
            diff_times.append(elapsed_ms(t0))
        results["local"]["changed_region_diff_ms"] = _stats(diff_times, iterations)

        win_times = []
        for _ in range(iterations):
            t0 = now_ns()
            win_core.get_active_window(refresh=True)
            win_times.append(elapsed_ms(t0))
        results["local"]["active_window_ms"] = _stats(win_times, iterations)

        ui_engine = get_ui_engine()
        ui_cold, ui_cached = [], []
        for _ in range(min(10, iterations)):
            t0 = now_ns()
            await ui_engine.run(ui_engine.find_ui_element_sync, name="BenchBtn", hwnd=target_hwnd, refresh=True)
            ui_cold.append(elapsed_ms(t0))
        for _ in range(iterations):
            t0 = now_ns()
            await ui_engine.run(ui_engine.find_ui_element_sync, name="BenchBtn", hwnd=target_hwnd, refresh=False)
            ui_cached.append(elapsed_ms(t0))
        results["local"]["ui_lookup_uncached_ms"] = _stats(ui_cold, min(10, iterations))
        results["local"]["ui_lookup_cached_ms"] = _stats(ui_cached, iterations)

        sys_times = []
        for _ in range(iterations):
            t0 = now_ns()
            sys_core.get_cpu_usage()
            sys_core.get_memory_usage()
            sys_times.append(elapsed_ms(t0))
        results["local"]["system_monitor_ms"] = _stats(sys_times, iterations)

        click_times = []
        for _ in range(iterations):
            t0 = now_ns()
            mouse_core.mouse_click(click_x, click_y, button="left", duration=0.0)
            click_times.append(elapsed_ms(t0))
        results["local"]["mouse_click_instant_ms"] = _stats(click_times, iterations)

        anim_times = []
        for i in range(5):
            tx = click_x + (40 if i % 2 == 0 else -40)
            t0 = now_ns()
            mouse_core.mouse_click(tx, click_y, button="left", duration=0.1)
            anim_times.append(elapsed_ms(t0))
        results["local"]["mouse_click_animated_100ms"] = _stats(anim_times, 5)

        # ---------------------------------------------------------------------
        # 2. End-to-End Persistent Stdio MCP Round-Trip Benchmarks
        # ---------------------------------------------------------------------
        transport = PythonStdioTransport(
            script_path=str(PROJECT_ROOT / "desktop_mcp" / "server.py"),
            python_cmd=sys.executable,
            env={"PYTHONPATH": str(PROJECT_ROOT)},
        )
        async with Client(transport) as client:
            # Warm up once
            await client.call_tool("health_check", {})

            async def _bench_tool(name: str, args: dict[str, Any], runs: int = iterations) -> dict[str, Any]:
                rtt_samples: list[float] = []
                server_samples: list[float] = []
                for _ in range(runs):
                    t0 = now_ns()
                    resp = await client.call_tool(name, args)
                    rtt = elapsed_ms(t0)
                    sc = resp.structured_content or {}
                    if sc.get("ok"):
                        rtt_samples.append(rtt)
                        if "execution_ms" in sc:
                            server_samples.append(float(sc["execution_ms"]))
                return {
                    "round_trip": _stats(rtt_samples, runs),
                    "server_exec": _stats(server_samples, runs),
                }

            results["mcp_stdio"]["health_check"] = await _bench_tool("health_check", {})
            results["mcp_stdio"]["get_active_window"] = await _bench_tool("get_active_window", {"refresh": True})
            results["mcp_stdio"]["capture_screen"] = await _bench_tool(
                "capture_screen", {"image_format": "jpeg", "quality": 80, "max_width": 1280}
            )
            results["mcp_stdio"]["capture_active_window"] = await _bench_tool(
                "capture_active_window", {"image_format": "jpeg", "quality": 80}
            )
            results["mcp_stdio"]["capture_screen_region"] = await _bench_tool(
                "capture_screen_region",
                {"x": pos["left"], "y": pos["top"], "width": 360, "height": 160, "image_format": "jpeg"},
            )
            results["mcp_stdio"]["map_roi_coordinates"] = await _bench_tool(
                "map_roi_coordinates", {"roi_x": 100, "roi_y": 50}
            )
            results["mcp_stdio"]["mouse_click_instant"] = await _bench_tool(
                "mouse_click", {"x": click_x, "y": click_y, "button": "left", "duration": 0.0}
            )
            # Keyboard typing throughput (20 chars per call)
            sample_text = "OctopusBench12345678"
            kb_rtt, kb_srv = [], []
            for _ in range(iterations):
                t0 = now_ns()
                resp = await client.call_tool("keyboard_write", {"text": sample_text, "interval": 0.0})
                rtt = elapsed_ms(t0)
                sc = resp.structured_content or {}
                if sc.get("ok"):
                    kb_rtt.append(rtt)
                    kb_srv.append(float(sc["execution_ms"]))
            avg_srv_s = max(1e-6, (sum(kb_srv) / len(kb_srv)) / 1000.0) if kb_srv else 1.0
            avg_rtt_s = max(1e-6, (sum(kb_rtt) / len(kb_rtt)) / 1000.0) if kb_rtt else 1.0
            results["mcp_stdio"]["keyboard_write_20chars"] = {
                "round_trip": _stats(kb_rtt, iterations),
                "server_exec": _stats(kb_srv, iterations),
                "throughput_chars_per_sec_local": round(len(sample_text) / avg_srv_s, 1),
                "throughput_chars_per_sec_e2e": round(len(sample_text) / avg_rtt_s, 1),
            }
            results["mcp_stdio"]["find_ui_element"] = await _bench_tool(
                "find_ui_element", {"name": "BenchBtn", "hwnd": target_hwnd}
            )
            results["mcp_stdio"]["get_cpu_usage"] = await _bench_tool("get_cpu_usage", {})
            results["mcp_stdio"]["get_memory_usage"] = await _bench_tool("get_memory_usage", {})
    finally:
        mouse_core.mouse_move(orig_pos["x"], orig_pos["y"], duration=0.0)
        target_proc.terminate()
        try:
            target_proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            target_proc.kill()
        get_ui_engine().shutdown()

    return results


def main() -> None:
    report = asyncio.run(run_benchmarks(iterations=20))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
