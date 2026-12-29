<div align="center">

# Octopus Desktop Control MCP

**High-performance, real-time Windows desktop automation server built with FastMCP, Win32 APIs, MSS, and UI Automation.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastMCP](https://img.shields.io/badge/MCP-FastMCP%20stdio-00A67E)](https://github.com/jlowin/fastmcp)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![Tools](https://img.shields.io/badge/MCP%20Tools-46-blueviolet)](#mcp-tool-reference-46-tools)
[![Tests](https://img.shields.io/badge/Tests-27%20Passed-brightgreen)](#automated-testing)

</div>

---

## Overview

**Octopus Desktop Control MCP** gives AI agents deterministic, low-latency control over a Windows desktop over persistent `stdio` transport. It combines native Win32 input & window management, thread-local `MSS` screen capture, a dedicated COM STA thread for Windows UI Automation (`pywinauto`), system/GPU telemetry, sandboxed file operations, and allowlisted shell execution—all protected by a multi-layered safety model.

### Key Highlights

- **Sub-2 ms MCP Round-Trip Latency**: `health_check` (`1.40 ms`), `get_active_window` (`1.47 ms`), `keyboard_write` (`1.55 ms`), `find_ui_element` (`1.99 ms`), and `mouse_click` (`2.27 ms`) end-to-end over `stdio`.
- **Fast Visual Observation**: Thread-local `MSS` screen capture + Pillow JPEG/PNG encoding in `~43.3 ms` end-to-end (`1280px` JPEG Q80).
- **Per-Monitor DPI Awareness v2**: Coordinates automatically align across high-DPI and multi-monitor Windows displays.
- **Dedicated UI Automation Engine**: Runs `pywinauto` inside an isolated COM STA thread with foreground-aware TTL caching (`0.072 ms` cached lookup).
- **46 Async MCP Tools**: Covers screen capture, mouse/keyboard input, UI tree inspection, app lifecycle, CPU/RAM/Disk/Network/GPU telemetry, sandboxed filesystem CRUD, shell commands, background observation, and emergency stop controls.
- **Defense-in-Depth Safety**: Emergency stop latch, re-entrant global input lock, directory sandboxing, command allowlist + destructive confirmation gates, and protected OS process guards.

---

## Architecture

```text
pc_control/
├── desktop_mcp/
│   ├── server.py              # FastMCP server, 46 async MCP tools, lifespan management
│   ├── config.py              # Pydantic Settings (.env) + Per-Monitor DPI Awareness v2
│   ├── core/
│   │   ├── screen.py          # Thread-local persistent MSS capture + Pillow encode/resize
│   │   ├── mouse.py           # Native Win32 SetCursorPos + SendInput & screen bounds checks
│   │   ├── keyboard.py        # Native Win32 SendInput (VK + KEYEVENTF_UNICODE) & hotkeys
│   │   ├── window.py          # Win32 EnumWindows (DWM cloaking filter) & foreground focus
│   │   ├── ui_inspector.py    # Dedicated COM STA UIA engine with foreground-aware cache
│   │   ├── process.py         # App resolution (PATH, App Paths registry), launch & close
│   │   ├── system.py          # psutil CPU/RAM/Disk/Network + NVML/nvidia-smi GPU metrics
│   │   ├── filesystem.py      # Sandboxed file CRUD restricted to permitted directories
│   │   ├── command.py         # Allowlisted PowerShell/CMD runner with timeout & guards
│   │   └── observer.py        # Optional background desktop observer (window/process/dhash)
│   └── utils/
│       ├── cache.py           # Thread-safe monotonic TTL cache with prefix invalidation
│       ├── performance.py     # Nanosecond timers & rolling latency percentiles
│       ├── validation.py      # Virtual screen bounds, key, path, and command validation
│       └── safety.py          # EmergencyStop latch, AutomationCoordinator lock, logging
├── tests/                     # 27 automated unit & integration tests (pytest + FastMCP Client)
├── benchmarks/
│   └── benchmark.py           # Local + end-to-end MCP stdio latency & throughput benchmark
├── scripts/
│   ├── install.ps1            # Dependency installer & verification script
│   ├── start_server.ps1       # Server launcher (foreground stdio or background check)
│   └── stop_server.ps1        # Clean process shutdown script
├── AGENTS.md                  # Agent operating loop (OBSERVE -> UNDERSTAND -> PLAN -> EXECUTE -> VERIFY)
├── requirements.txt
└── .env.example
```

---

## MCP Tool Reference (46 Tools)

| Category | Count | Tools |
| :--- | :---: | :--- |
| **Screen & Windows** | 5 | `get_screen_info`, `capture_screen`, `get_active_window`, `get_open_windows`, `focus_window` |
| **Mouse Control** | 6 | `mouse_move`, `mouse_click`, `mouse_double_click`, `mouse_drag`, `mouse_scroll`, `get_mouse_position` |
| **Keyboard Control** | 5 | `keyboard_type`, `keyboard_press`, `keyboard_hotkey`, `keyboard_write`, `keyboard_release_all` |
| **UI Automation** | 5 | `get_ui_tree`, `find_ui_element`, `click_ui_element`, `read_ui_element`, `set_ui_element_value` |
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
git clone https://github.com/VermaAgentiX/Octopus-Desktop-Control-MCP.git
cd Octopus-Desktop-Control-MCP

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
      "command": "C:\\path\\to\\Octopus-Desktop-Control-MCP\\.venv\\Scripts\\python.exe",
      "args": [
        "-m",
        "desktop_mcp.server"
      ],
      "cwd": "C:\\path\\to\\Octopus-Desktop-Control-MCP",
      "env": {
        "PYTHONPATH": "C:\\path\\to\\Octopus-Desktop-Control-MCP",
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

### Local Core Execution
| Operation | Avg (ms) | Median (ms) | P95 (ms) | Max (ms) |
| :--- | ---: | ---: | ---: | ---: |
| Screenshot Capture (`MSS`) | 17.854 | 17.663 | 19.681 | 21.595 |
| Screenshot Encode (JPEG Q80, 1280px) | 23.253 | 23.009 | 24.319 | 30.315 |
| Screenshot Total (Capture + Encode) | 41.854 | 41.451 | 45.619 | 50.495 |
| Active Window Detection | 0.008 | 0.005 | 0.009 | 0.052 |
| UI Element Lookup (Uncached, 10 runs) | 6.456 | 5.559 | 6.306 | 14.391 |
| UI Element Lookup (Cached) | 0.072 | 0.066 | 0.112 | 0.123 |
| Mouse Click (Win32 `SendInput`) | 0.777 | 0.492 | 1.611 | 4.464 |
| System Monitor (CPU + Memory) | 8.037 | 0.100 | 0.506 | 158.060 |

### End-to-End MCP `stdio` Round-Trip
| MCP Tool | Round-Trip Avg (ms) | Round-Trip Median (ms) | Round-Trip P95 (ms) | Server Exec Avg (ms) |
| :--- | ---: | ---: | ---: | ---: |
| `health_check` | 1.403 | 1.304 | 1.847 | 0.006 |
| `get_active_window` | 1.471 | 1.386 | 1.508 | 0.193 |
| `capture_screen` (JPEG 1280w + `ImageContent`) | 43.325 | 42.023 | 47.803 | 40.704 |
| `mouse_click` | 2.273 | 2.078 | 2.800 | 0.726 |
| `keyboard_write` (20 chars) | 1.552 | 1.353 | 2.156 | 0.272 |
| `find_ui_element` | 1.985 | 1.387 | 1.858 | 0.622 |
| `get_cpu_usage` | 1.418 | 1.374 | 1.498 | 0.172 |
| `get_memory_usage` | 8.970 | 1.505 | 2.325 | 7.630 |

**Keyboard Throughput (`keyboard_write`):** `73,488.9 chars/sec` local · `12,885.4 chars/sec` end-to-end MCP `stdio`.

Re-run benchmarks anytime:
```powershell
python benchmarks\benchmark.py
```

---

## Automated Testing

Run the full unit and integration test suite (27 tests):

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
