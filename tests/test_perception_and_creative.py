"""Unit tests for combined perception, interaction policy, and Bugatti Paint blueprint."""

from desktop_mcp.core import agent_policy as policy_core
from desktop_mcp.core import creative as creative_core
from desktop_mcp.core import perception as perc_core


def test_bugatti_chiron_plan_stays_within_canvas():
    canvas = {"left": 197, "top": 173, "width": 1525, "height": 821}
    plan = creative_core.build_bugatti_chiron_plan(canvas)
    db = plan["drawing_bounds"]
    assert db["left"] >= canvas["left"]
    assert db["top"] >= canvas["top"]
    assert db["left"] + db["width"] <= canvas["left"] + canvas["width"]
    assert db["top"] + db["height"] <= canvas["top"] + canvas["height"]

    layers = plan["layers"]
    sil = layers["1_main_body_silhouette"]["silhouette"]
    assert sil[0] == sil[-1]  # watertight closed loop

    # Verify both wheels stay inside canvas bounds
    for wkey in ("rear_wheel", "front_wheel"):
        x1, y1, x2, y2 = layers["3_wheels_and_tires"][wkey]["tire_rect"]
        assert canvas["left"] <= x1 < x2 <= canvas["left"] + canvas["width"]
        assert canvas["top"] <= y1 < y2 <= canvas["top"] + canvas["height"]
        assert len(layers["3_wheels_and_tires"][wkey]["spokes"]) == 8


def test_analyze_canvas_state_on_screen_region():
    res = perc_core.analyze_canvas_state(canvas_region={"left": 100, "top": 100, "width": 300, "height": 200})
    assert res["total_pixels"] == 300 * 200
    assert 0.0 <= res["ink_coverage_ratio"] <= 1.0
    assert isinstance(res["potential_flood_leak"], bool)


def test_plan_interaction_strategy_modes():
    paint_plan = policy_core.plan_interaction_strategy("Draw a Bugatti Chiron", target_app="mspaint.exe")
    assert paint_plan["strategy"]["mode"] == "creative_canvas"
    assert len(paint_plan["strategy"]["steps"]) == 6

    browser_plan = policy_core.plan_interaction_strategy("Search Python FastMCP", target_app="chrome.exe")
    assert browser_plan["strategy"]["mode"] == "browser_navigation_and_roi"

    exp_plan = policy_core.plan_interaction_strategy("Create new folder", target_app="explorer.exe")
    assert exp_plan["strategy"]["mode"] == "semantic_desktop_file_ops"
