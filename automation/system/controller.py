"""Safe system telemetry and basic settings control for AIRA.

Adapted from JARVIS actions/system_monitor.py and actions/computer_settings.py
(Copyright (c) 2026 FatihMakes, CC BY-NC 4.0).
"""

from __future__ import annotations

import platform
from typing import Any, Dict


class SystemController:
    """Provides safe, read-mostly system telemetry and bounded settings."""

    def get_system_info(self) -> Dict[str, Any]:
        info: Dict[str, Any] = {
            "os": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        }
        try:
            import psutil

            info["cpu_percent"] = psutil.cpu_percent(interval=0.1)
            mem = psutil.virtual_memory()
            info["ram_total_gb"] = round(mem.total / (1024**3), 2)
            info["ram_used_percent"] = mem.percent
            disk = psutil.disk_usage("/")
            info["disk_free_gb"] = round(disk.free / (1024**3), 2)
            batt = psutil.sensors_battery()
            if batt is not None:
                info["battery_percent"] = batt.percent
                info["power_plugged"] = batt.power_plugged
        except ImportError:
            info["telemetry_note"] = "psutil not installed; limited telemetry"
        return info
