"""Tests for Windows UI Automation tree inspection and element caching."""

import pytest

from desktop_mcp.core.ui_inspector import get_ui_engine
from desktop_mcp.utils.validation import ValidationError


@pytest.mark.asyncio
async def test_ui_tree_and_caching():
    engine = get_ui_engine()
    engine.invalidate_cache()

    tree1 = await engine.run(engine.get_ui_tree_sync, max_depth=2, max_elements=40, refresh=True)
    assert tree1["cache_hit"] is False
    assert tree1["element_count"] >= 1
    root = tree1["tree"]
    assert "element_id" in root

    tree2 = await engine.run(engine.get_ui_tree_sync, max_depth=2, max_elements=40, refresh=False)
    assert tree2["cache_hit"] is True
    assert tree2["hwnd"] == tree1["hwnd"]

    # Read root element from cache
    read_res = await engine.run(engine.read_ui_element_sync, root["element_id"])
    assert read_res["element_id"] == root["element_id"]


@pytest.mark.asyncio
async def test_find_ui_element_and_errors():
    engine = get_ui_engine()
    res = await engine.run(engine.find_ui_element_sync, control_type="Window")
    assert "matches" in res
    assert res["count"] >= 1

    with pytest.raises(ValidationError):
        await engine.run(engine.find_ui_element_sync)

    with pytest.raises(LookupError):
        await engine.run(engine.read_ui_element_sync, "el_99999999")
