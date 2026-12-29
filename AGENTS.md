# AGENTS.md — Octopus Desktop Control MCP Operating Instructions

This document defines the mandatory operating protocol for Google Antigravity agents controlling this Windows PC via the `octopus-desktop-control` MCP server.

---

## 1. Core Execution Loop

Always follow this five-stage cycle for every desktop task:

```
OBSERVE → UNDERSTAND → PLAN → EXECUTE → VERIFY
```

1. **OBSERVE**:
   - Call `get_active_window()`, `get_open_windows()`, or `get_desktop_state()` before interacting.
   - Call `capture_screen()` when visual layout, web content, or unexposed UI controls must be inspected.
   - Call `get_ui_tree()` / `find_ui_element()` when interacting with native desktop applications.
2. **UNDERSTAND**:
   - Identify whether the target application is already running or needs to be launched.
   - Determine whether semantic UI Automation (`click_ui_element`, `set_ui_element_value`) can handle the action directly.
3. **PLAN**:
   - Break multi-step UI tasks into minimal atomic steps.
   - Minimize round trips: batch read-only inspection only when needed and avoid redundant full-resolution screenshots.
4. **EXECUTE**:
   - Prefer **UI Automation** (`find_ui_element` → `click_ui_element` / `set_ui_element_value`) over raw coordinate clicking whenever controls are exposed.
   - Use **keyboard shortcuts** (`keyboard_hotkey`) such as `["ctrl", "l"]` (address bar), `["ctrl", "t"]` (new tab), `["ctrl", "s"]` (save) instead of hunting for toolbar icons.
   - Fall back to `mouse_click(x, y)` only for canvas/web elements or controls not reachable via UIA.
5. **VERIFY**:
   - After launching an app, submitting a form, or navigating, verify the outcome with `get_active_window()`, `read_ui_element()`, `list_directory()`/`read_file()`, or `capture_screen()`.
   - Never assume an action succeeded without checking state.

---

## 2. Standard Workflows

### Workflow A: Open VS Code and Create a Python File
1. **OBSERVE**: Call `get_open_windows()` to check if VS Code (`Code.exe`) is already open.
2. **EXECUTE (Launch/Focus)**:
   - If not running: `open_application("vscode", wait_for_window=True)`.
   - If running: `focus_window(process_name="Code.exe")`.
3. **VERIFY**: Call `get_active_window()` to confirm VS Code is focused and responsive.
4. **EXECUTE (Create File)**:
   - Prefer creating the file directly in the permitted directory or opening via `open_application("vscode", arguments=[file_path])`, or use `keyboard_hotkey(["ctrl", "n"])` → `keyboard_write(code)` → `keyboard_hotkey(["ctrl", "s"])` and enter the filename.
5. **VERIFY**: Call `read_file(file_path)` or `capture_screen()` to confirm the file exists with expected content.

### Workflow B: Open Chrome, Search GitHub, Open Repository, Capture Screenshot
1. **OBSERVE**: Call `get_open_windows()` to see if `chrome.exe` is already running.
2. **EXECUTE**:
   - If not running: `open_application("chrome", wait_for_window=True)`.
   - Otherwise: `focus_window(process_name="chrome.exe")`.
3. **NAVIGATE**:
   - Press `keyboard_hotkey(["ctrl", "l"])` to focus the address bar.
   - Type `https://github.com` with `keyboard_write("https://github.com")` and press `keyboard_press("enter")`.
4. **VERIFY & INTERACT**:
   - Wait briefly or check `get_active_window()` until title updates to GitHub.
   - Use `capture_screen()` or `find_ui_element()` to locate the search box / repository link, navigate to the repository, and verify page load.
5. **FINAL CAPTURE**: Call `capture_screen()` to return the verified visual screenshot to the user.

---

## 3. Performance Best Practices

- **Reuse UI cache**: Avoid passing `refresh=True` to `get_ui_tree` / `find_ui_element` unless the UI actually changed within the same window.
- **Keep screenshot payloads lean**: Use default `image_format="jpeg"`, `quality=80`, `max_width=1280` unless crisp fine text requires `png` or a targeted `region`.
- **Use `region` capture** when monitoring a small dialog or status bar.
- **Use `keyboard_write`** for text entry (uses native Win32 Unicode `SendInput` with zero artificial delay).

---

## 4. Safety & Confirmation Rules

- **Never** bypass safety guards, disable Windows Defender/antivirus, or modify UAC settings.
- **Always** ask the user for explicit confirmation before:
  - Deleting files (`delete_file(..., confirm=True)`).
  - Force-closing applications (`close_application(..., force=True, confirm=True)`).
  - Running destructive or privileged shell commands (`confirm_destructive=True`).
  - Sending external messages, emails, submitting payments, or changing security settings.
- If unexpected UI behavior occurs during automation, call `emergency_stop()` immediately to halt input and release modifier keys.
