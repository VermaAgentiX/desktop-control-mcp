"""Windows UI Automation (UIA) inspector and semantic control interaction."""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import pythoncom
import win32gui
from pywinauto.controls.uiawrapper import UIAWrapper
from pywinauto.uia_defines import IUIA, NoPatternInterfaceError
from pywinauto.uia_element_info import UIAElementInfo

from desktop_mcp.config import get_settings
from desktop_mcp.core import keyboard as kb_core
from desktop_mcp.core import mouse as mouse_core
from desktop_mcp.utils.validation import ValidationError


@dataclass
class _UISnapshot:
    hwnd: int
    title: str
    created_at: float
    tree: dict[str, Any]
    elements_by_id: dict[str, dict[str, Any]] = field(default_factory=dict)
    raw_by_id: dict[str, UIAElementInfo] = field(default_factory=dict)


class UIAutomationEngine:
    """Persistent single-thread COM STA engine for Windows UI Automation."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="desktop-mcp-uia")
        self._com_initialized = False
        self._iuia: IUIA | None = None
        self._snapshot: _UISnapshot | None = None
        self._snapshot_lock = threading.Lock()
        self._id_counter = 0

    def _ensure_com(self) -> None:
        if not self._com_initialized:
            pythoncom.CoInitialize()
            self._iuia = IUIA()
            self._com_initialized = True

    def _ensure_executor(self) -> ThreadPoolExecutor:
        with self._snapshot_lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="desktop-mcp-uia")
                self._com_initialized = False
            return self._executor

    async def run(self, func: Any, *args: Any, timeout: float | None = None, **kwargs: Any) -> Any:
        loop = asyncio.get_running_loop()
        eff_timeout = timeout if timeout is not None else get_settings().action_timeout_sec
        executor = self._ensure_executor()
        return await asyncio.wait_for(
            loop.run_in_executor(executor, lambda: func(*args, **kwargs)),
            timeout=eff_timeout,
        )

    def invalidate_cache(self) -> None:
        with self._snapshot_lock:
            self._snapshot = None

    def _is_snapshot_valid(self, hwnd: int) -> bool:
        settings = get_settings()
        with self._snapshot_lock:
            if self._snapshot is None:
                return False
            if self._snapshot.hwnd != hwnd:
                return False
            if (time.monotonic() - self._snapshot.created_at) > settings.ui_cache_ttl_sec:
                return False
            try:
                current_title = win32gui.GetWindowText(hwnd) if hwnd else ""
            except Exception:
                current_title = ""
            if current_title != self._snapshot.title:
                return False
            return True

    def _next_id(self) -> str:
        self._id_counter += 1
        return f"el_{self._id_counter}"

    def _extract_node(self, elem: UIAElementInfo, depth: int) -> dict[str, Any]:
        rect = elem.rectangle
        left, top, right, bottom = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
        width = max(0, right - left)
        height = max(0, bottom - top)
        try:
            enabled = bool(elem.enabled)
        except Exception:
            enabled = True
        try:
            visible = bool(elem.visible)
        except Exception:
            visible = width > 0 and height > 0

        return {
            "name": elem.name or "",
            "automation_id": elem.automation_id or "",
            "control_type": elem.control_type or "",
            "class_name": elem.class_name or "",
            "enabled": enabled,
            "visible": visible,
            "depth": depth,
            "rect": {
                "left": left,
                "top": top,
                "right": right,
                "bottom": bottom,
                "width": width,
                "height": height,
                "center_x": left + width // 2,
                "center_y": top + height // 2,
            },
        }

    def get_ui_tree_sync(
        self,
        hwnd: int | None = None,
        max_depth: int | None = None,
        max_elements: int | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        self._ensure_com()
        settings = get_settings()
        target_hwnd = int(hwnd) if hwnd is not None else int(win32gui.GetForegroundWindow() or 0)
        if not target_hwnd or not win32gui.IsWindow(target_hwnd):
            raise LookupError("No valid target/foreground window found for UI inspection.")

        if not refresh and self._is_snapshot_valid(target_hwnd):
            with self._snapshot_lock:
                assert self._snapshot is not None
                return {
                    "cache_hit": True,
                    "hwnd": self._snapshot.hwnd,
                    "title": self._snapshot.title,
                    "element_count": len(self._snapshot.elements_by_id),
                    "tree": self._snapshot.tree,
                }

        eff_depth = settings.ui_max_depth if max_depth is None else max(1, min(12, int(max_depth)))
        eff_max = (
            settings.ui_max_elements
            if max_elements is None
            else max(10, min(1000, int(max_elements)))
        )

        root_elem = UIAElementInfo(handle_or_elem=target_hwnd)
        title = win32gui.GetWindowText(target_hwnd) or root_elem.name or ""

        elements_by_id: dict[str, dict[str, Any]] = {}
        raw_by_id: dict[str, UIAElementInfo] = {}

        def _walk(elem: UIAElementInfo, depth: int) -> dict[str, Any] | None:
            if len(elements_by_id) >= eff_max:
                return None
            el_id = self._next_id()
            node = self._extract_node(elem, depth)
            node["element_id"] = el_id
            elements_by_id[el_id] = node
            raw_by_id[el_id] = elem

            children_out: list[dict[str, Any]] = []
            if depth < eff_depth and len(elements_by_id) < eff_max:
                try:
                    children = elem.children()
                except Exception:
                    children = []
                for child in children:
                    if len(elements_by_id) >= eff_max:
                        break
                    child_node = _walk(child, depth + 1)
                    if child_node is not None:
                        children_out.append(child_node)
            if children_out:
                node["children"] = children_out
            return node

        tree = _walk(root_elem, 0) or {}
        snapshot = _UISnapshot(
            hwnd=target_hwnd,
            title=title,
            created_at=time.monotonic(),
            tree=tree,
            elements_by_id=elements_by_id,
            raw_by_id=raw_by_id,
        )
        with self._snapshot_lock:
            self._snapshot = snapshot

        return {
            "cache_hit": False,
            "hwnd": target_hwnd,
            "title": title,
            "element_count": len(elements_by_id),
            "truncated": len(elements_by_id) >= eff_max,
            "tree": tree,
        }

    def find_ui_element_sync(
        self,
        name: str | None = None,
        automation_id: str | None = None,
        control_type: str | None = None,
        hwnd: int | None = None,
        exact: bool = False,
        refresh: bool = False,
        limit: int = 25,
    ) -> dict[str, Any]:
        if not name and not automation_id and not control_type:
            raise ValidationError("Provide at least one filter: name, automation_id, or control_type.")

        tree_info = self.get_ui_tree_sync(hwnd=hwnd, refresh=refresh)
        with self._snapshot_lock:
            snapshot = self._snapshot
            if snapshot is None:
                return {"matches": [], "count": 0, "cache_hit": False}
            items = list(snapshot.elements_by_id.values())

        name_l = name.lower() if name else None
        aid_l = automation_id.lower() if automation_id else None
        ct_l = control_type.lower() if control_type else None

        matches: list[dict[str, Any]] = []
        for item in items:
            item_name = (item.get("name") or "").lower()
            item_aid = (item.get("automation_id") or "").lower()
            item_ct = (item.get("control_type") or "").lower()

            if name_l is not None:
                if exact and item_name != name_l:
                    continue
                if not exact and name_l not in item_name:
                    continue
            if aid_l is not None:
                if exact and item_aid != aid_l:
                    continue
                if not exact and aid_l not in item_aid:
                    continue
            if ct_l is not None:
                if exact and item_ct != ct_l:
                    continue
                if not exact and ct_l not in item_ct:
                    continue

            # Return lightweight summary without nested children
            summary = {k: v for k, v in item.items() if k != "children"}
            matches.append(summary)
            if len(matches) >= limit:
                break

        return {
            "matches": matches,
            "count": len(matches),
            "hwnd": tree_info["hwnd"],
            "title": tree_info["title"],
            "cache_hit": tree_info["cache_hit"],
        }

    def _get_raw_element(self, element_id: str) -> tuple[UIAElementInfo, dict[str, Any]]:
        with self._snapshot_lock:
            if self._snapshot is None or element_id not in self._snapshot.raw_by_id:
                raise LookupError(
                    f"UI element '{element_id}' not found in cache. Call get_ui_tree or find_ui_element first."
                )
            fg = int(win32gui.GetForegroundWindow() or 0)
            if self._snapshot.hwnd != fg:
                # Still allow if target window still exists, otherwise fail cleanly
                if not win32gui.IsWindow(self._snapshot.hwnd):
                    self._snapshot = None
                    raise LookupError("Target window closed; UI element cache invalidated.")
            return self._snapshot.raw_by_id[element_id], self._snapshot.elements_by_id[element_id]

    def click_ui_element_sync(self, element_id: str) -> dict[str, Any]:
        self._ensure_com()
        raw_elem, meta = self._get_raw_element(element_id)
        wrapper = UIAWrapper(raw_elem)

        # Prefer semantic UIA patterns before coordinate clicking
        try:
            wrapper.iface_invoke.Invoke()
            self.invalidate_cache()
            return {"element_id": element_id, "method": "uia_invoke", "element": meta.get("name", "")}
        except (NoPatternInterfaceError, Exception):
            pass

        try:
            wrapper.iface_toggle.Toggle()
            self.invalidate_cache()
            return {"element_id": element_id, "method": "uia_toggle", "element": meta.get("name", "")}
        except (NoPatternInterfaceError, Exception):
            pass

        try:
            wrapper.iface_selection_item.Select()
            self.invalidate_cache()
            return {"element_id": element_id, "method": "uia_select", "element": meta.get("name", "")}
        except (NoPatternInterfaceError, Exception):
            pass

        # Fallback: click center of bounding rectangle
        rect = raw_elem.rectangle
        cx = int((rect.left + rect.right) // 2)
        cy = int((rect.top + rect.bottom) // 2)
        if rect.width() <= 0 or rect.height() <= 0:
            raise RuntimeError(f"Element '{element_id}' has no valid clickable bounding rectangle.")
        mouse_core.mouse_click(cx, cy, button="left", clicks=1, duration=0.1)
        self.invalidate_cache()
        return {
            "element_id": element_id,
            "method": "coordinate_center_click",
            "x": cx,
            "y": cy,
            "element": meta.get("name", ""),
        }

    def read_ui_element_sync(self, element_id: str) -> dict[str, Any]:
        self._ensure_com()
        raw_elem, meta = self._get_raw_element(element_id)
        wrapper = UIAWrapper(raw_elem)

        value: str | None = None
        try:
            value = wrapper.iface_value.CurrentValue
        except (NoPatternInterfaceError, Exception):
            pass

        if value is None:
            try:
                legacy = wrapper.legacy_properties()
                value = legacy.get("Value") or None
            except Exception:
                pass

        toggle_state: int | None = None
        try:
            toggle_state = int(wrapper.iface_toggle.CurrentToggleState)
        except (NoPatternInterfaceError, Exception):
            pass

        texts: list[str] = []
        try:
            texts = [t for t in wrapper.texts() if t]
        except Exception:
            pass

        info = {k: v for k, v in meta.items() if k != "children"}
        info.update(
            {
                "value": value,
                "toggle_state": toggle_state,
                "texts": texts,
            }
        )
        return info

    def set_ui_element_value_sync(self, element_id: str, value: str) -> dict[str, Any]:
        self._ensure_com()
        raw_elem, meta = self._get_raw_element(element_id)
        wrapper = UIAWrapper(raw_elem)

        try:
            wrapper.iface_value.SetValue(str(value))
            self.invalidate_cache()
            return {
                "element_id": element_id,
                "method": "uia_value_pattern",
                "value": str(value),
                "element": meta.get("name", ""),
            }
        except (NoPatternInterfaceError, Exception):
            pass

        # Fallback: focus element, select all, and write Unicode text
        try:
            wrapper.set_focus()
        except Exception:
            rect = raw_elem.rectangle
            if rect.width() > 0 and rect.height() > 0:
                mouse_core.mouse_click(
                    int((rect.left + rect.right) // 2),
                    int((rect.top + rect.bottom) // 2),
                )
        kb_core.keyboard_hotkey(["ctrl", "a"])
        kb_core.keyboard_write(str(value))
        self.invalidate_cache()
        return {
            "element_id": element_id,
            "method": "focus_and_type",
            "value": str(value),
            "element": meta.get("name", ""),
        }

    def shutdown(self) -> None:
        with self._snapshot_lock:
            if self._executor is not None:
                self._executor.shutdown(wait=False, cancel_futures=True)
                self._executor = None
                self._com_initialized = False
                self._iuia = None


_uia_engine: UIAutomationEngine | None = None
_uia_lock = threading.Lock()


def get_ui_engine() -> UIAutomationEngine:
    global _uia_engine
    with _uia_lock:
        if _uia_engine is None:
            _uia_engine = UIAutomationEngine()
        return _uia_engine
