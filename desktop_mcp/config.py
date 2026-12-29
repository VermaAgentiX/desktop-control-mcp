"""Configuration management for Octopus Desktop Control MCP."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_COMMAND_ALLOWLIST: tuple[str, ...] = (
    "dir",
    "ls",
    "get-childitem",
    "get-content",
    "get-process",
    "get-service",
    "get-date",
    "get-location",
    "get-item",
    "get-itemproperty",
    "test-path",
    "select-object",
    "where-object",
    "measure-object",
    "sort-object",
    "format-table",
    "echo",
    "write-output",
    "pwd",
    "type",
    "findstr",
    "where",
    "which",
    "python",
    "pip",
    "pytest",
    "git",
    "node",
    "npm",
    "npx",
    "systeminfo",
    "ipconfig",
    "hostname",
    "whoami",
    "tasklist",
    "nvidia-smi",
    "ver",
    "echo.",
)


def _default_permitted_dirs() -> list[str]:
    candidates = [
        str(PROJECT_ROOT),
        str(Path.home()),
        tempfile.gettempdir(),
    ]
    projects_dir = Path("C:/Projects")
    if projects_dir.exists():
        candidates.append(str(projects_dir))
    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for item in candidates:
        resolved = str(Path(item).resolve())
        norm = resolved.lower()
        if norm not in seen:
            seen.add(norm)
            unique.append(resolved)
    return unique


def _split_semicolon_or_comma(value: str | list[str]) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if not value:
        return []
    sep = ";" if ";" in value else ","
    return [part.strip() for part in value.split(sep) if part.strip()]


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_prefix="DESKTOP_MCP_",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    permitted_dirs: list[str] = Field(default_factory=_default_permitted_dirs)
    command_allowlist: list[str] = Field(default_factory=lambda: list(DEFAULT_COMMAND_ALLOWLIST))

    command_timeout_sec: float = Field(default=30.0, ge=1.0, le=300.0)
    action_timeout_sec: float = Field(default=15.0, ge=0.5, le=120.0)

    default_image_format: Literal["jpeg", "png"] = "jpeg"
    default_image_quality: int = Field(default=80, ge=1, le=95)
    max_image_width: int = Field(default=1280, ge=0, le=7680)

    screen_cache_ttl_sec: float = Field(default=5.0, ge=0.0, le=60.0)
    window_cache_ttl_sec: float = Field(default=0.25, ge=0.0, le=10.0)
    ui_cache_ttl_sec: float = Field(default=2.0, ge=0.0, le=30.0)

    ui_max_depth: int = Field(default=4, ge=1, le=12)
    ui_max_elements: int = Field(default=150, ge=10, le=1000)

    max_workers: int = Field(default=6, ge=2, le=32)
    allow_destructive: bool = False
    enable_command_tools: bool = True

    observation_enabled: bool = False
    observation_interval_sec: float = Field(default=0.5, ge=0.1, le=30.0)

    log_level: str = "INFO"
    log_file: str = Field(default_factory=lambda: str(PROJECT_ROOT / "logs" / "desktop_mcp.log"))

    @field_validator("permitted_dirs", mode="before")
    @classmethod
    def _parse_permitted_dirs(cls, value: str | list[str]) -> list[str]:
        items = _split_semicolon_or_comma(value)
        return [str(Path(p).expanduser().resolve()) for p in items]

    @field_validator("command_allowlist", mode="before")
    @classmethod
    def _parse_allowlist(cls, value: str | list[str]) -> list[str]:
        return [item.lower() for item in _split_semicolon_or_comma(value)]

    def resolved_permitted_paths(self) -> list[Path]:
        return [Path(p).resolve() for p in self.permitted_dirs]


_settings_instance: Settings | None = None


def get_settings() -> Settings:
    """Return cached settings singleton."""
    global _settings_instance
    if _settings_instance is None:
        _settings_instance = Settings()
    return _settings_instance


def reload_settings() -> Settings:
    """Reload settings from environment/.env (useful for tests)."""
    global _settings_instance
    _settings_instance = Settings()
    return _settings_instance


def set_dpi_awareness() -> bool:
    """Ensure process is Per-Monitor DPI Aware v2 for accurate coordinates."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return True
        shcore = ctypes.windll.shcore
        if hasattr(shcore, "SetProcessDpiAwareness"):
            # PROCESS_PER_MONITOR_DPI_AWARE = 2
            shcore.SetProcessDpiAwareness(2)
            return True
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
            return True
        except Exception:
            return False
    return False
