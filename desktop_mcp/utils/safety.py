"""Safety primitives: emergency stop, automation lock, bounded concurrency, and stderr/file logging."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, TypeVar

from desktop_mcp.config import get_settings

T = TypeVar("T")


class EmergencyStopError(RuntimeError):
    """Raised when automation is halted due to an active emergency stop."""


class EmergencyStop:
    """Thread-safe emergency stop latch for all desktop input automation."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._reason: str = ""
        self._lock = threading.Lock()

    def trigger(self, reason: str = "Emergency stop triggered") -> None:
        with self._lock:
            self._reason = reason
            self._event.set()

    def reset(self) -> None:
        with self._lock:
            self._reason = ""
            self._event.clear()

    def is_stopped(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str:
        with self._lock:
            return self._reason

    def check(self) -> None:
        if self._event.is_set():
            raise EmergencyStopError(self._reason or "Emergency stop is active.")


class AutomationCoordinator:
    """Coordinates bounded thread offloading and exclusive input-device locking."""

    def __init__(self, max_workers: int = 6) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="desktop-mcp-worker",
        )
        # Exclusive lock for mouse + keyboard mutations so inputs never interleave
        self._input_thread_lock = threading.RLock()
        self._input_async_locks: dict[int, asyncio.Lock] = {}
        self._concurrency_semaphores: dict[int, asyncio.Semaphore] = {}
        self._meta_lock = threading.Lock()
        self._max_workers = max_workers

    def _get_loop_primitives(self) -> tuple[asyncio.Lock, asyncio.Semaphore]:
        loop = asyncio.get_running_loop()
        loop_id = id(loop)
        with self._meta_lock:
            if loop_id not in self._input_async_locks:
                self._input_async_locks[loop_id] = asyncio.Lock()
                self._concurrency_semaphores[loop_id] = asyncio.Semaphore(self._max_workers)
            return self._input_async_locks[loop_id], self._concurrency_semaphores[loop_id]

    def _ensure_executor(self) -> ThreadPoolExecutor:
        with self._meta_lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers,
                    thread_name_prefix="desktop-mcp-worker",
                )
            return self._executor

    async def run_blocking(
        self,
        func: Callable[..., T],
        *args: Any,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> T:
        """Offload a synchronous Win32/MSS/psutil call onto bounded thread pool."""
        _, sem = self._get_loop_primitives()
        loop = asyncio.get_running_loop()
        effective_timeout = timeout if timeout is not None else get_settings().action_timeout_sec
        executor = self._ensure_executor()
        async with sem:
            coro = loop.run_in_executor(executor, lambda: func(*args, **kwargs))
            return await asyncio.wait_for(coro, timeout=effective_timeout)

    async def run_input_action(
        self,
        func: Callable[..., T],
        *args: Any,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> T:
        """Execute a mouse/keyboard action serialized under the global automation lock."""
        get_emergency_stop().check()
        async_lock, sem = self._get_loop_primitives()
        loop = asyncio.get_running_loop()
        effective_timeout = timeout if timeout is not None else get_settings().action_timeout_sec
        executor = self._ensure_executor()

        def _guarded() -> T:
            get_emergency_stop().check()
            with self._input_thread_lock:
                get_emergency_stop().check()
                return func(*args, **kwargs)

        async with async_lock:
            async with sem:
                coro = loop.run_in_executor(executor, _guarded)
                return await asyncio.wait_for(coro, timeout=effective_timeout)

    def shutdown(self) -> None:
        with self._meta_lock:
            if self._executor is not None:
                self._executor.shutdown(wait=False, cancel_futures=True)
                self._executor = None


_emergency_stop = EmergencyStop()
_coordinator: AutomationCoordinator | None = None
_coordinator_lock = threading.Lock()


def get_emergency_stop() -> EmergencyStop:
    return _emergency_stop


def get_coordinator() -> AutomationCoordinator:
    global _coordinator
    with _coordinator_lock:
        if _coordinator is None:
            _coordinator = AutomationCoordinator(max_workers=get_settings().max_workers)
        return _coordinator


def configure_logging() -> logging.Logger:
    """Configure structured logging strictly to stderr and log file (never stdout)."""
    settings = get_settings()
    logger = logging.getLogger("desktop_mcp")
    if logger.handlers:
        return logger

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logger.setLevel(level)
    logger.propagate = False

    formatter = logging.Formatter(
        fmt='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)r}',
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setLevel(level)
    stderr_handler.setFormatter(formatter)
    logger.addHandler(stderr_handler)

    try:
        log_path = Path(settings.log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except Exception:
        # Fallback cleanly to stderr only if log directory is read-only
        pass

    return logger
