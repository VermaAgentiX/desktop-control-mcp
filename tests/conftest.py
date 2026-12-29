"""Shared test fixtures for Octopus Desktop Control MCP."""

import sys
from pathlib import Path

import pytest

ROOT = str(Path(__file__).resolve().parent.parent)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from desktop_mcp.utils.cache import get_cache
from desktop_mcp.utils.safety import get_emergency_stop


@pytest.fixture(autouse=True)
def _reset_safety_and_cache():
    get_emergency_stop().reset()
    get_cache().clear()
    yield
    get_emergency_stop().reset()
