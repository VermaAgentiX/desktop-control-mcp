"""System resource monitoring using psutil and NVML (with graceful GPU fallbacks)."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

import psutil

# Prime psutil CPU percent baseline so non-blocking interval=None calls return valid values
psutil.cpu_percent(interval=None)
psutil.cpu_percent(interval=None, percpu=True)

_nvml_lock = threading.Lock()
_nvml_state: str = "uninitialized"  # "uninitialized" | "ready" | "unavailable"

_net_lock = threading.Lock()
_last_net: tuple[float, int, int] | None = None


def _ensure_nvml() -> bool:
    global _nvml_state
    with _nvml_lock:
        if _nvml_state == "ready":
            return True
        if _nvml_state == "unavailable":
            return False
        try:
            import pynvml

            pynvml.nvmlInit()
            _nvml_state = "ready"
            return True
        except Exception:
            _nvml_state = "unavailable"
            return False


def shutdown_gpu_monitor() -> None:
    global _nvml_state
    with _nvml_lock:
        if _nvml_state == "ready":
            try:
                import pynvml

                pynvml.nvmlShutdown()
            except Exception:
                pass
            _nvml_state = "uninitialized"


def get_system_info() -> dict[str, Any]:
    """Return static and uptime system metadata."""
    vm = psutil.virtual_memory()
    boot_ts = psutil.boot_time()
    uptime_sec = max(0.0, time.time() - boot_ts)
    freq = psutil.cpu_freq()
    gpu = get_gpu_usage()

    return {
        "hostname": platform.node(),
        "os": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "architecture": platform.machine(),
        "processor": platform.processor(),
        "python_version": sys.version.split()[0],
        "cpu_cores_physical": psutil.cpu_count(logical=False) or 0,
        "cpu_cores_logical": psutil.cpu_count(logical=True) or 0,
        "cpu_max_freq_mhz": round(freq.max, 1) if freq else None,
        "total_memory_gb": round(vm.total / (1024**3), 2),
        "uptime_seconds": round(uptime_sec, 1),
        "gpu_available": gpu["available"],
        "gpus": [g["name"] for g in gpu.get("gpus", [])],
    }


def get_cpu_usage(per_cpu: bool = False, interval: float = 0.0) -> dict[str, Any]:
    """Return CPU utilization percent and frequency."""
    eff_interval = None if interval <= 0 else min(5.0, float(interval))
    total_pct = psutil.cpu_percent(interval=eff_interval)
    freq = psutil.cpu_freq()
    data: dict[str, Any] = {
        "cpu_percent": round(float(total_pct), 2),
        "physical_cores": psutil.cpu_count(logical=False) or 0,
        "logical_cores": psutil.cpu_count(logical=True) or 0,
        "current_freq_mhz": round(freq.current, 1) if freq else None,
    }
    if per_cpu:
        data["per_cpu_percent"] = [round(float(x), 2) for x in psutil.cpu_percent(interval=None, percpu=True)]
    return data


def get_memory_usage() -> dict[str, Any]:
    """Return RAM and swap memory utilization."""
    vm = psutil.virtual_memory()
    sw = psutil.swap_memory()
    gb = 1024**3
    return {
        "total_gb": round(vm.total / gb, 2),
        "available_gb": round(vm.available / gb, 2),
        "used_gb": round(vm.used / gb, 2),
        "percent": round(float(vm.percent), 2),
        "swap_total_gb": round(sw.total / gb, 2),
        "swap_used_gb": round(sw.used / gb, 2),
        "swap_percent": round(float(sw.percent), 2),
    }


def get_gpu_usage() -> dict[str, Any]:
    """Return NVIDIA GPU utilization via NVML or nvidia-smi, gracefully reporting unavailability."""
    if _ensure_nvml():
        try:
            import pynvml

            count = pynvml.nvmlDeviceGetCount()
            gpus: list[dict[str, Any]] = []
            for idx in range(count):
                handle = pynvml.nvmlDeviceGetHandleByIndex(idx)
                name = pynvml.nvmlDeviceGetName(handle)
                if isinstance(name, bytes):
                    name = name.decode("utf-8", errors="replace")
                util = pynvml.nvmlDeviceGetUtilizationRates(handle)
                mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
                try:
                    temp = int(pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU))
                except Exception:
                    temp = None
                gpus.append(
                    {
                        "index": idx,
                        "name": name,
                        "gpu_utilization_percent": int(util.gpu),
                        "memory_utilization_percent": int(util.memory),
                        "memory_used_mb": round(mem.used / (1024**2), 1),
                        "memory_total_mb": round(mem.total / (1024**2), 1),
                        "temperature_c": temp,
                    }
                )
            return {"available": True, "backend": "nvml", "gpus": gpus}
        except Exception as exc:
            return {
                "available": False,
                "backend": "nvml",
                "reason": f"NVML query failed: {exc}",
                "gpus": [],
            }

    # Fallback: check nvidia-smi if present
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            out = subprocess.check_output(
                [
                    smi,
                    "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                text=True,
                timeout=3.0,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            gpus = []
            for line in out.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 6:
                    gpus.append(
                        {
                            "index": int(parts[0]),
                            "name": parts[1],
                            "gpu_utilization_percent": float(parts[2]),
                            "memory_used_mb": float(parts[3]),
                            "memory_total_mb": float(parts[4]),
                            "temperature_c": float(parts[5]),
                        }
                    )
            return {"available": bool(gpus), "backend": "nvidia-smi", "gpus": gpus}
        except Exception as exc:
            return {"available": False, "backend": "nvidia-smi", "reason": str(exc), "gpus": []}

    return {
        "available": False,
        "backend": "none",
        "reason": "No supported GPU telemetry interface (NVML / nvidia-smi) available.",
        "gpus": [],
    }


def get_disk_usage(path: str | None = None) -> dict[str, Any]:
    """Return disk partition usage and global I/O counters."""
    gb = 1024**3
    if path:
        usage = psutil.disk_usage(path)
        return {
            "path": path,
            "total_gb": round(usage.total / gb, 2),
            "used_gb": round(usage.used / gb, 2),
            "free_gb": round(usage.free / gb, 2),
            "percent": round(float(usage.percent), 2),
        }

    partitions: list[dict[str, Any]] = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            partitions.append(
                {
                    "device": part.device,
                    "mountpoint": part.mountpoint,
                    "fstype": part.fstype,
                    "total_gb": round(usage.total / gb, 2),
                    "used_gb": round(usage.used / gb, 2),
                    "free_gb": round(usage.free / gb, 2),
                    "percent": round(float(usage.percent), 2),
                }
            )
        except (PermissionError, OSError):
            continue

    io = psutil.disk_io_counters()
    return {
        "partitions": partitions,
        "io_counters": {
            "read_mb": round(io.read_bytes / (1024**2), 2),
            "write_mb": round(io.write_bytes / (1024**2), 2),
            "read_count": int(io.read_count),
            "write_count": int(io.write_count),
        }
        if io
        else None,
    }


def get_network_usage() -> dict[str, Any]:
    """Return network I/O totals, active interface count, and computed throughput."""
    global _last_net
    now = time.monotonic()
    counters = psutil.net_io_counters()
    mb = 1024**2

    sent_mbps: float | None = None
    recv_mbps: float | None = None
    with _net_lock:
        if _last_net is not None:
            prev_t, prev_sent, prev_recv = _last_net
            dt = now - prev_t
            if dt > 0.01:
                sent_mbps = round(((counters.bytes_sent - prev_sent) * 8) / (dt * 1_000_000), 3)
                recv_mbps = round(((counters.bytes_recv - prev_recv) * 8) / (dt * 1_000_000), 3)
        _last_net = (now, counters.bytes_sent, counters.bytes_recv)

    stats = psutil.net_if_stats()
    active_ifaces = [name for name, st in stats.items() if st.isup]

    return {
        "bytes_sent_mb": round(counters.bytes_sent / mb, 2),
        "bytes_recv_mb": round(counters.bytes_recv / mb, 2),
        "packets_sent": int(counters.packets_sent),
        "packets_recv": int(counters.packets_recv),
        "errin": int(counters.errin),
        "errout": int(counters.errout),
        "send_mbps": sent_mbps,
        "recv_mbps": recv_mbps,
        "active_interfaces": active_ifaces,
    }
