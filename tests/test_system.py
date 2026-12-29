"""Tests for system resource monitoring and graceful GPU fallback."""

from unittest.mock import patch

from desktop_mcp.core import system


def test_system_metrics():
    info = system.get_system_info()
    assert info["os"] == "Windows"
    assert info["cpu_cores_logical"] >= 1
    assert info["total_memory_gb"] > 0

    cpu = system.get_cpu_usage(per_cpu=True)
    assert 0.0 <= cpu["cpu_percent"] <= 100.0
    assert len(cpu["per_cpu_percent"]) == cpu["logical_cores"]

    mem = system.get_memory_usage()
    assert mem["total_gb"] > 0
    assert 0.0 <= mem["percent"] <= 100.0

    disk = system.get_disk_usage()
    assert len(disk["partitions"]) >= 1

    net1 = system.get_network_usage()
    net2 = system.get_network_usage()
    assert net1["bytes_recv_mb"] >= 0
    assert len(net2["active_interfaces"]) >= 0


def test_gpu_graceful_unavailable_fallback():
    gpu_real = system.get_gpu_usage()
    assert "available" in gpu_real

    with patch.object(system, "_ensure_nvml", return_value=False), patch("shutil.which", return_value=None):
        gpu_missing = system.get_gpu_usage()
        assert gpu_missing["available"] is False
        assert gpu_missing["gpus"] == []
        assert "reason" in gpu_missing
