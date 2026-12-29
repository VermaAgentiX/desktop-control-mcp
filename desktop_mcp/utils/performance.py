"""High-resolution timing and latency tracking utilities."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator


def now_ns() -> int:
    """Return high-resolution monotonic timestamp in nanoseconds."""
    return time.perf_counter_ns()


def elapsed_ms(start_ns: int) -> float:
    """Compute elapsed milliseconds from start_ns rounded to 3 decimal places."""
    return round((time.perf_counter_ns() - start_ns) / 1_000_000.0, 3)


@dataclass
class TimingSpan:
    """Context manager result holding measured execution duration in milliseconds."""

    start_ns: int = field(default_factory=now_ns)
    duration_ms: float = 0.0

    def stop(self) -> float:
        self.duration_ms = elapsed_ms(self.start_ns)
        return self.duration_ms


@contextmanager
def measure_time() -> Iterator[TimingSpan]:
    """Measure a code block with high-resolution monotonic timer."""
    span = TimingSpan()
    try:
        yield span
    finally:
        span.stop()


class PerformanceTracker:
    """Thread-safe rolling latency and success tracker per operation."""

    def __init__(self, window_size: int = 200) -> None:
        self._window_size = window_size
        self._lock = threading.Lock()
        self._latencies: dict[str, deque[float]] = defaultdict(
            lambda: deque(maxlen=self._window_size)
        )
        self._counts: dict[str, int] = defaultdict(int)
        self._errors: dict[str, int] = defaultdict(int)

    def record(self, operation: str, duration_ms: float, success: bool = True) -> None:
        with self._lock:
            self._latencies[operation].append(duration_ms)
            self._counts[operation] += 1
            if not success:
                self._errors[operation] += 1

    def summary(self, operation: str | None = None) -> dict[str, Any]:
        with self._lock:
            if operation is not None:
                return self._summarize_one(operation)
            return {op: self._summarize_one(op) for op in sorted(self._counts)}

    def _summarize_one(self, op: str) -> dict[str, Any]:
        samples = sorted(self._latencies.get(op, ()))
        total = self._counts.get(op, 0)
        errors = self._errors.get(op, 0)
        if not samples:
            return {
                "count": total,
                "errors": errors,
                "avg_ms": 0.0,
                "median_ms": 0.0,
                "p95_ms": 0.0,
                "max_ms": 0.0,
            }
        n = len(samples)
        mid = n // 2
        median = samples[mid] if n % 2 == 1 else (samples[mid - 1] + samples[mid]) / 2.0
        p95_idx = min(n - 1, int(0.95 * (n - 1)))
        return {
            "count": total,
            "errors": errors,
            "avg_ms": round(sum(samples) / n, 3),
            "median_ms": round(median, 3),
            "p95_ms": round(samples[p95_idx], 3),
            "max_ms": round(samples[-1], 3),
        }

    def reset(self) -> None:
        with self._lock:
            self._latencies.clear()
            self._counts.clear()
            self._errors.clear()


_tracker = PerformanceTracker()


def get_performance_tracker() -> PerformanceTracker:
    """Return global performance tracker singleton."""
    return _tracker


def ok_response(data: dict[str, Any], execution_ms: float) -> dict[str, Any]:
    """Build a uniform success response payload with timing metadata."""
    return {
        "ok": True,
        "execution_ms": execution_ms,
        **data,
    }


def error_response(
    error: str,
    execution_ms: float,
    error_type: str = "ExecutionError",
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a uniform structured error response payload."""
    payload: dict[str, Any] = {
        "ok": False,
        "error_type": error_type,
        "error": error,
        "execution_ms": execution_ms,
    }
    if details:
        payload["details"] = details
    return payload
