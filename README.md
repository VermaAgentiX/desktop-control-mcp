<div align="center">

# Octopus Desktop Control MCP

**High-performance, real-time Windows desktop automation server built with FastMCP, Win32 APIs, MSS, and UI Automation.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastMCP](https://img.shields.io/badge/MCP-FastMCP%20stdio-00A67E)](https://github.com/jlowin/fastmcp)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![Tools](https://img.shields.io/badge/MCP%20Tools-60-blueviolet)](#mcp-tool-reference-60-tools)
[![Tests](https://img.shields.io/badge/Tests-34%20Passed-brightgreen)](#automated-testing)

</div>

---

## Overview

**Octopus Desktop Control MCP** gives AI agents deterministic, low-latency control over a Windows desktop over persistent `stdio` transport. It combines native Win32 input & window management, thread-local `MSS` screen capture, a dedicated COM STA thread for Windows UI Automation (`pywinauto`), system/GPU telemetry, sandboxed file operations, and allowlisted shell execution—all protected by a multi-layered safety model.

### Key Highlights

- **Intelligent ROI Visual Perception**: Progressively narrows attention (`FULL SCREEN → APPLICATION WINDOW → ROI → ELEMENT`), cutting capture+encode latency by **5.43×** (`36.76 ms → 6.77 ms`) and payload size by **91.31%** (`71.9 KB → 6.2 KB`), with built-in frame deduplication and `numpy` changed-region detection.
- **Centralized Coordinate Mapping & Visual Context**: Every cropped ROI preserves an exact affine `CoordinateTransform` (`origin_x, origin_y, scale_x, scale_y`) mapped centrally by `VisualContextManager`.
- **Sub-2 ms MCP Round-Trip Latency**: `health_check` (`1.50 ms`), `get_active_window` (`1.49 ms`), `map_roi_coordinates` (`1.47 ms`), `find_ui_element` (`1.52 ms` median), and `mouse_click` (`2.39 ms`) end-to-end over `stdio`.
- **Event-Driven Observation & Combined Perception**: Uses native Windows `SetWinEventHook` + adaptive polling, UIA region discovery, Windows `Windows.Media.Ocr` fallback, and `numpy` canvas/flood-leak analysis.
- **Creative Application Intelligence**: UIA-guided workspace discovery, scaled geometric planning, native shape tool selection (`Oval`, `Line`, `Rectangle`, `Fill`, `Text`), and layered verification for MS Paint.
- **60 Async MCP Tools & Defense-in-Depth Safety**: Emergency stop latch, re-entrant global input lock, directory sandboxing, command allowlist + destructive confirmation gates, and protected OS process guards.

---

## Architecture

```text
pc_control/
├── desktop_mcp/
│   ├── server.py              # FastMCP server, 60 async MCP tools, lifespan management
│   ├── config.py              # Pydantic Settings (.env) + Per-Monitor DPI Awareness v2
│   ├── core/
│   │   ├── screen.py          # Persistent MSS capture, ROI cropping, dedup & numpy diffing
│   │   ├── context.py         # VisualContextManager & centralized ROI-to-desktop mapping
│   │   ├── perception.py      # UIA interface discovery, Windows OCR fallback & canvas analysis
│   │   ├── creative.py        # MS Paint workspace discovery, geometric planner & verification
│   │   ├── agent_policy.py    # Observe-Think-Act-Verify strategy & tool selection policy
│   │   ├── mouse.py           # Native Win32 SetCursorPos + SendInput & screen bounds checks
│   │   ├── keyboard.py        # Native Win32 SendInput (VK + KEYEVENTF_UNICODE) & hotkeys
│   │   ├── window.py          # Win32 EnumWindows (DWM cloaking filter) & foreground focus
│   │   ├── ui_inspector.py    # Dedicated COM STA UIA engine with foreground-aware cache
│   │   ├── process.py         # App resolution (PATH, App Paths registry), launch & close
│   │   ├── system.py          # psutil CPU/RAM/Disk/Network + NVML/nvidia-smi GPU metrics
│   │   ├── filesystem.py      # Sandboxed file CRUD restricted to permitted directories
│   │   ├── command.py         # Allowlisted PowerShell/CMD runner with timeout & guards
│   │   └── observer.py        # Event-driven (SetWinEventHook) + adaptive desktop observer
│   └── utils/
│       ├── cache.py           # Thread-safe monotonic TTL cache with prefix invalidation
│       ├── performance.py     # Nanosecond timers & rolling latency percentiles
│       ├── validation.py      # Virtual screen bounds, key, path, and command validation
│       └── safety.py          # EmergencyStop latch, AutomationCoordinator lock, logging
├── tests/                     # 34 automated unit & integration tests (pytest + FastMCP Client)
├── benchmarks/
│   └── benchmark.py           # Local + end-to-end MCP stdio & Full-Screen vs ROI benchmark
├── scripts/
│   ├── install.ps1            # Dependency installer & verification script
│   ├── start_server.ps1       # Server launcher (foreground stdio or background check)
│   └── stop_server.ps1        # Clean process shutdown script
├── AGENTS.md                  # Agent operating loop (OBSERVE -> UNDERSTAND -> PLAN -> EXECUTE -> VERIFY)
├── requirements.txt
└── .env.example
```

---

## MCP Tool Reference (60 Tools)

| Category | Count | Tools |
| :--- | :---: | :--- |
| **Screen & ROI Perception** | 14 | `get_screen_info`, `capture_screen`, `capture_screen_region`, `capture_active_window`, `capture_element`, `capture_region_around`, `capture_toolbar_region`, `capture_canvas_region`, `capture_changed_regions`, `detect_interface_regions`, `read_text_in_region`, `get_active_window`, `get_open_windows`, `focus_window` |
| **Mouse Control** | 6 | `mouse_move`, `mouse_click`, `mouse_double_click`, `mouse_drag`, `mouse_scroll`, `get_mouse_position` |
| **Keyboard Control** | 5 | `keyboard_type`, `keyboard_press`, `keyboard_hotkey`, `keyboard_write`, `keyboard_release_all` |
| **UI Automation** | 5 | `get_ui_tree`, `find_ui_element`, `click_ui_element`, `read_ui_element`, `set_ui_element_value` |
| **Visual Context & Creative** | 5 | `get_visual_context`, `map_roi_coordinates`, `plan_interaction_strategy`, `inspect_paint_workspace`, `paint_draw_bugatti` |
| **App Management** | 4 | `open_application`, `close_application`, `get_running_processes`, `get_process_info` |
| **System Telemetry** | 6 | `get_system_info`, `get_cpu_usage`, `get_memory_usage`, `get_gpu_usage`, `get_disk_usage`, `get_network_usage` |
| **File Management** | 6 | `list_directory`, `read_file`, `create_directory`, `move_file`, `copy_file`, `delete_file` |
| **Command Execution** | 2 | `run_powershell`, `run_cmd` |
| **Observer & Safety** | 7 | `start_observation`, `stop_observation`, `get_desktop_state`, `get_observation_events`, `emergency_stop`, `reset_emergency_stop`, `health_check` |

---

## Quick Start (Windows)

### Prerequisites
- **Windows 10 / 11**
- **Python 3.11+**

### 1. Clone & Install

```powershell
git clone https://github.com/VermaAgentiX/desktop-control-mcp.git
cd desktop-control-mcp

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Or run the included PowerShell installer (creates `.venv` if needed, installs dependencies, copies `.env`, and runs `pytest`):

```powershell
.\scripts\install.ps1
```

### 2. Configure Your MCP Client

Add the server to your MCP client configuration (e.g., `mcp_config.json` for Google Antigravity, Claude Desktop, or Cursor) using persistent `stdio` transport:

```json
{
  "mcpServers": {
    "octopus-desktop-control": {
      "command": "C:\\path\\to\\desktop-control-mcp\\.venv\\Scripts\\python.exe",
      "args": [
        "-m",
        "desktop_mcp.server"
      ],
      "cwd": "C:\\path\\to\\desktop-control-mcp",
      "env": {
        "PYTHONPATH": "C:\\path\\to\\desktop-control-mcp",
        "PYTHONUNBUFFERED": "1"
      }
    }
  }
}
```

> **Note:** Diagnostic logs are written exclusively to `stderr` and `logs/desktop_mcp.log` so `stdout` remains clean for JSON-RPC frames.

### 3. Startup & Shutdown Helpers

```powershell
# Foreground stdio run
.\scripts\start_server.ps1

# Background test run
.\scripts\start_server.ps1 -Background

# Clean shutdown
.\scripts\stop_server.ps1
```

---

## Configuration (`.env`)

All settings use the `DESKTOP_MCP_` prefix via `pydantic-settings`. Copy `.env.example` to `.env` to customize:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DESKTOP_MCP_PERMITTED_DIRS` | Project root, User Home, Temp, `C:\Projects` | Semicolon-separated directories allowed for file tools |
| `DESKTOP_MCP_COMMAND_ALLOWLIST` | Read-only & dev CLI tools (`dir`, `git`, `python`, etc.) | Allowed base commands for `run_powershell` / `run_cmd` |
| `DESKTOP_MCP_COMMAND_TIMEOUT_SEC` | `30.0` | Max execution timeout for shell commands |
| `DESKTOP_MCP_ACTION_TIMEOUT_SEC` | `15.0` | Max execution timeout for blocking desktop actions |
| `DESKTOP_MCP_DEFAULT_IMAGE_FORMAT` | `jpeg` | Default screenshot format (`jpeg` or `png`) |
| `DESKTOP_MCP_DEFAULT_IMAGE_QUALITY` | `80` | Default JPEG compression quality (`1`–`95`) |
| `DESKTOP_MCP_MAX_IMAGE_WIDTH` | `1280` | Default downscale width cap (`0` disables resize) |
| `DESKTOP_MCP_ALLOW_DESTRUCTIVE` | `false` | Global toggle for destructive file/command operations |
| `DESKTOP_MCP_ENABLE_COMMAND_TOOLS` | `true` | Enable or disable `run_powershell` and `run_cmd` |
| `DESKTOP_MCP_OBSERVATION_ENABLED` | `false` | Auto-start background desktop observer on server boot |

---

## Performance Benchmarks

Measured on Windows 11 (Python 3.11.0, 1920×1080 primary display, NVIDIA GeForce RTX 4050 Laptop GPU) over 20 iterations per metric (`100.0%` success rate):

### Full-Screen vs. ROI Observation Comparison
| Metric | Full Screen (1920×1080 → 1280w) | ROI (360×160) | Improvement |
| :--- | ---: | ---: | ---: |
| Capture + Encode Avg (ms) | `36.764` | `6.765` | **5.43× faster** |
| MCP `stdio` Round-Trip Avg (ms) | `39.427` | `6.909` | **5.71× faster** |
| Encoded JPEG Payload (bytes) | `71,906` | `6,249` | **91.31% smaller** |

### Local Core Execution
| Operation | Avg (ms) | Median (ms) | P95 (ms) | Max (ms) |
| :--- | ---: | ---: | ---: | ---: |
| Full Screenshot Total (`Capture + Encode`) | 36.764 | 35.004 | 40.874 | 65.362 |
| ROI Screenshot Total (`360×160`) | 6.765 | 6.870 | 7.329 | 7.338 |
| Changed-Region Pixel Diff (`numpy`) | 76.461 | 76.540 | 78.671 | 79.000 |
| Active Window Detection | 0.008 | 0.005 | 0.009 | 0.056 |
| UI Element Lookup (Uncached, 10 runs) | 6.731 | 5.665 | 7.344 | 14.797 |
| UI Element Lookup (Cached) | 0.080 | 0.070 | 0.116 | 0.148 |
| Mouse Click (Win32 `SendInput`) | 0.796 | 0.463 | 1.221 | 6.183 |
| System Monitor (CPU + Memory) | 7.862 | 0.111 | 0.530 | 154.458 |

### End-to-End MCP `stdio` Round-Trip
| MCP Tool | Round-Trip Avg (ms) | Round-Trip Median (ms) | Round-Trip P95 (ms) | Server Exec Avg (ms) |
| :--- | ---: | ---: | ---: | ---: |
| `health_check` | 1.498 | 1.403 | 1.987 | 0.032 |
| `get_active_window` | 1.487 | 1.399 | 1.553 | 0.183 |
| `map_roi_coordinates` | 1.471 | 1.387 | 1.591 | 0.019 |
| `capture_screen` (JPEG 1280w + `ImageContent`) | 39.427 | 37.215 | 41.375 | 37.028 |
| `capture_active_window` | 7.185 | 6.910 | 7.435 | 5.430 |
| `capture_screen_region` (`360×160`) | 6.909 | 6.926 | 7.306 | 5.262 |
| `mouse_click` | 2.394 | 2.212 | 2.658 | 0.748 |
| `keyboard_write` (20 chars) | 9.272 | 9.111 | 9.913 | 7.504 |
| `find_ui_element` | 3.429 | 1.518 | 2.209 | 1.948 |
| `get_cpu_usage` | 1.549 | 1.502 | 1.561 | 0.200 |
| `get_memory_usage` | 9.080 | 1.516 | 2.317 | 7.729 |

Re-run benchmarks anytime:
```powershell
python benchmarks\benchmark.py
```

---

## Visual Attention & Coordinate Mapping

The perception layer progressively narrows visual attention instead of polling full-screen screenshots:

```text
FULL SCREEN (initial only) ─▶ APPLICATION WINDOW ─▶ REGION OF INTEREST (ROI) ─▶ UI ELEMENT
```

Every cropped or scaled screenshot returns an affine `coordinate_transform` (`origin_x`, `origin_y`, `scale_x`, `scale_y`) managed centrally by `VisualContextManager`. Calling `map_roi_coordinates(roi_x, roi_y)` converts image-local coordinates back to exact Windows desktop pixels.

---

## Live Acceptance Verification

Verified end-to-end over persistent `stdio` MCP transport (`0` full-screen captures, `100%` ROI-based visual observation):

| Acceptance Test | Workflow & Tools Exercised | Verification Outcome |
| :--- | :--- | :--- |
| **MS Paint (Bugatti Chiron)** | `plan_interaction_strategy` → `inspect_paint_workspace` → `paint_draw_bugatti` (7 layers, native `Line`/`Oval`/`Rectangle`/`Fill`/`Text`) → `capture_canvas_region` | **Passed** (`27.98 ms` canvas ROI, `0` flood leaks, 28 color buckets) |
| **File Explorer** | `open_application("explorer")` → `get_ui_tree` → `create_directory` → `list_directory` → `capture_active_window` | **Passed** (`36.25 ms` window ROI, folder verified) |
| **Chrome Browser** | `open_application("chrome")` → `Ctrl+T` / `Ctrl+L` → `keyboard_write` → `get_active_window` → `capture_active_window` | **Passed** (`23.64 ms` window ROI, search results verified) |
| **VS Code** | `create_directory` → `list_directory` → `read_file` → `open_application("vscode")` → `get_active_window` → `capture_active_window` | **Passed** (`100.99 ms` window ROI, `hello_mcp.py` verified) |

---

## Automated Testing

Run the full unit and integration test suite (34 tests):

```powershell
python -m pytest -v
```

---

## Safety Model

- **Emergency Stop**: `emergency_stop()` immediately latches a global halt blocking all mouse, keyboard, and UI click/write calls and releases any held modifier keys. Resume explicitly with `reset_emergency_stop()`.
- **Global Input Lock**: Mouse and keyboard operations acquire an exclusive re-entrant lock (`AutomationCoordinator`) so concurrent async tool calls never interleave keystrokes and clicks.
- **Directory Sandboxing**: All filesystem tools resolve paths and reject traversal outside `DESKTOP_MCP_PERMITTED_DIRS`.
- **Command Policy**: `run_powershell` and `run_cmd` enforce `DESKTOP_MCP_COMMAND_ALLOWLIST`, unconditionally block security/antivirus/UAC/disk-wipe commands, and require `confirm_destructive=True` for mutating or destructive operations.
- **Protected Processes**: `close_application` blocks termination of critical OS processes (`csrss.exe`, `lsass.exe`, `dwm.exe`, `explorer.exe`, etc.).

---

## Agent Operating Protocol

See [`AGENTS.md`](./AGENTS.md) for the recommended five-stage desktop automation loop:

```text
OBSERVE → UNDERSTAND → PLAN → EXECUTE → VERIFY
```

---

## Troubleshooting

1. **MCP Client Does Not Show `octopus-desktop-control` Tools**
   - Verify your JSON config is valid and restart/reload MCP servers in your client.
   - Ensure `PYTHONPATH` points to the repository root so `python -m desktop_mcp.server` resolves cleanly.
2. **Coordinates Appear Offset on High-DPI / Multi-Monitor Displays**
   - `config.set_dpi_awareness()` enables `PER_MONITOR_AWARE_V2` at startup. Run `get_screen_info(refresh=True)` to inspect virtual desktop bounds.
3. **UI Automation Cannot Find Elements Inside a Browser or Electron App**
   - Some web/Electron surfaces do not expose complete DOM accessibility trees until focused; fall back to `capture_screen()` + `mouse_click(x, y)` or keyboard shortcuts (`Ctrl+L`, `Tab`, `Enter`).
4. **GPU Metrics Report `available: false`**
   - Systems without an NVIDIA GPU or NVML driver gracefully return `{"available": false, "reason": ...}` instead of raising an error.
5. **File or Command Call Returns `PermissionDeniedError` / `ApprovalRequiredError`**
   - Add required paths to `DESKTOP_MCP_PERMITTED_DIRS` or commands to `DESKTOP_MCP_COMMAND_ALLOWLIST` in `.env`.
   - Pass `confirm=True` / `confirm_destructive=True` only after explicit user approval.
