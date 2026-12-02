"""Collect static and live system information.

Only the standard library, psutil and built-in Windows tools are used, so the
app stays lightweight and nothing is uploaded anywhere.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import psutil

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NO_WINDOW = _CREATE_NO_WINDOW


@dataclass
class GpuInfo:
    name: str
    driver_version: str = "Unknown"
    driver_date: str = "Unknown"
    vram_gb: float | None = None
    status: str = "OK"


@dataclass
class DiskSummary:
    total: int = 0
    used: int = 0
    free: int = 0
    count: int = 0


@dataclass
class StaticSystemInfo:
    cpu_name: str = "Unknown processor"
    physical_cores: int | None = None
    logical_cores: int | None = None
    max_freq_mhz: int | None = None
    ram_total: int = 0
    disks: DiskSummary = field(default_factory=DiskSummary)
    os_name: str = "Windows"
    os_version: str = ""
    os_build: str = ""
    architecture: str = platform.machine() or "Unknown"
    hostname: str = platform.node() or "Unknown"
    boot_time: float = 0.0
    gpus: list[GpuInfo] = field(default_factory=list)
    collected_at: datetime = field(default_factory=datetime.now)


def format_bytes(value: float, *, decimals: int = 1) -> str:
    """Format a byte count with binary units, e.g. 16.0 GB."""
    size = float(value)
    if size <= 0:
        return "0 B"
    units = ("B", "KB", "MB", "GB", "TB", "PB")
    index = 0
    while size >= 1024 and index < len(units) - 1:
        size /= 1024
        index += 1
    if index == 0:
        return f"{int(size)} B"
    return f"{size:.{decimals}f} {units[index]}"


def format_uptime(seconds: float) -> str:
    seconds = max(0, int(seconds))
    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _query_registry(root: int, path: str, value: str) -> Any | None:
    try:
        import winreg

        with winreg.OpenKey(root, path) as key:
            data, _ = winreg.QueryValueEx(key, value)
            return data
    except Exception:
        return None


def _cpu_name() -> str:
    name = _query_registry(
        0x80000002,  # HKEY_LOCAL_MACHINE
        r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        "ProcessorNameString",
    )
    if not name:
        name = platform.processor()
    if not name:
        return "Unknown processor"
    return re.sub(r"\s+", " ", str(name)).strip()


def _windows_details() -> tuple[str, str, str]:
    """Return (marketing name, version, build) for the running Windows."""
    try:
        import winreg

        path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:

            def read(name: str) -> str:
                try:
                    return str(winreg.QueryValueEx(key, name)[0])
                except Exception:
                    return ""

            product = read("ProductName") or "Windows"
            edition_id = read("EditionID")
            display_version = read("DisplayVersion")
            build_number = read("CurrentBuildNumber")
            ubr = read("UBR")

        editions = {
            "Core": "Home",
            "CoreSingleLanguage": "Home",
            "CoreCountrySpecific": "Home",
            "Professional": "Pro",
            "ProfessionalN": "Pro",
            "Enterprise": "Enterprise",
            "EnterpriseN": "Enterprise",
            "Education": "Education",
            "IoTEnterprise": "IoT Enterprise",
            "ServerStandard": "Server Standard",
            "ServerDatacenter": "Server Datacenter",
        }
        edition = editions.get(edition_id, edition_id or "")

        try:
            build_int = int(build_number)
        except (TypeError, ValueError):
            build_int = 0

        if "server" in product.lower():
            name = product
        elif build_int >= 22000:
            name = f"Windows 11 {edition}".strip()
        elif build_int >= 10240:
            name = f"Windows 10 {edition}".strip()
        else:
            name = product

        build = build_number
        if ubr and ubr != "0":
            build = f"{build_number}.{ubr}"
        return name, display_version, build
    except Exception:
        return platform.system() or "Windows", platform.release(), platform.version()


def _architecture() -> str:
    machine = (platform.machine() or "").upper()
    if machine in {"AMD64", "X86_64"}:
        return "64-bit (x64)"
    if machine in {"ARM64", "AARCH64"}:
        return "64-bit (ARM)"
    if machine in {"X86", "I386", "I686"}:
        return "32-bit (x86)"
    return machine or "Unknown"


def run_powershell_json(script: str, timeout: int = 25) -> Any:
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if not powershell:
        return None
    try:
        result = subprocess.run(
            [
                powershell,
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                "$ProgressPreference='SilentlyContinue'; "
                "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; " + script,
            ],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )
        output = (result.stdout or "").strip()
        if not output:
            return None
        return json.loads(output)
    except Exception:
        return None


_run_powershell_json = run_powershell_json


def _parse_driver_date(raw: Any) -> str:
    if not raw:
        return "Unknown"
    text = str(raw)
    match = re.search(r"Date\((\d+)\)", text)
    if match:
        try:
            return datetime.fromtimestamp(int(match.group(1)) / 1000).strftime("%Y-%m-%d")
        except Exception:
            return "Unknown"
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        return match.group(0)
    return "Unknown"


def _registry_vram(name: str) -> float | None:
    try:
        import winreg

        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            index = 0
            while True:
                try:
                    subkey_name = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                if not re.fullmatch(r"\d{4}", subkey_name):
                    continue
                try:
                    with winreg.OpenKey(root, subkey_name) as subkey:
                        desc = str(winreg.QueryValueEx(subkey, "DriverDesc")[0])
                        if desc.lower() != name.lower() and name.lower() not in desc.lower():
                            continue
                        try:
                            size, _ = winreg.QueryValueEx(
                                subkey, r"HardwareInformation.qwMemorySize"
                            )
                            if int(size) > 0:
                                return int(size) / (1024**3)
                        except Exception:
                            pass
                except Exception:
                    continue
    except Exception:
        pass
    return None


def _nvidia_smi() -> list[tuple[str, float | None, str]]:
    candidates = [
        shutil.which("nvidia-smi"),
        r"C:\Windows\System32\nvidia-smi.exe",
        r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
    ]
    executable = next((c for c in candidates if c and os.path.exists(c)), None)
    if not executable:
        return []
    try:
        result = subprocess.run(
            [
                executable,
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
            creationflags=_CREATE_NO_WINDOW,
        )
        rows: list[tuple[str, float | None, str]] = []
        for line in (result.stdout or "").splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 3:
                continue
            try:
                vram = float(parts[1]) / 1024 if parts[1] else None
            except ValueError:
                vram = None
            rows.append((parts[0], vram, parts[2]))
        return rows
    except Exception:
        return []


def _gpus() -> list[GpuInfo]:
    payload = _run_powershell_json(
        "Get-CimInstance -ClassName Win32_VideoController | "
        "Select-Object Name,DriverVersion,DriverDate,AdapterRAM,Status | "
        "ConvertTo-Json -Compress"
    )
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return []

    gpus: list[GpuInfo] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = str(item.get("Name") or "").strip()
        if not name:
            continue
        vram_gb = _registry_vram(name)
        if vram_gb is None:
            try:
                adapter_ram = int(item.get("AdapterRAM") or 0)
                if 0 < adapter_ram < 2**32:
                    vram_gb = adapter_ram / (1024**3)
            except (TypeError, ValueError):
                pass
        gpus.append(
            GpuInfo(
                name=name,
                driver_version=str(item.get("DriverVersion") or "Unknown"),
                driver_date=_parse_driver_date(item.get("DriverDate")),
                vram_gb=vram_gb,
                status=str(item.get("Status") or "OK"),
            )
        )

    nvidia = _nvidia_smi()
    for gpu in gpus:
        if nvidia and "nvidia" in gpu.name.lower():
            _, vram, driver = nvidia.pop(0)
            if vram:
                gpu.vram_gb = vram
            if driver:
                gpu.driver_version = driver
    return gpus


def _disks() -> DiskSummary:
    summary = DiskSummary()
    try:
        for partition in psutil.disk_partitions(all=False):
            if "cdrom" in partition.opts.lower():
                continue
            try:
                usage = psutil.disk_usage(partition.mountpoint)
            except (PermissionError, OSError):
                continue
            summary.total += usage.total
            summary.used += usage.used
            summary.free += usage.free
            summary.count += 1
    except Exception:
        pass
    return summary


def collect_static_info() -> StaticSystemInfo:
    with ThreadPoolExecutor(max_workers=3) as pool:
        fut_gpus = pool.submit(_gpus)
        fut_disks = pool.submit(_disks)
        fut_win = pool.submit(_windows_details)

        physical = psutil.cpu_count(logical=False)
        logical = psutil.cpu_count(logical=True)
        try:
            max_freq = int(psutil.cpu_freq().max or 0) or None
        except Exception:
            max_freq = None
        try:
            ram_total = int(psutil.virtual_memory().total)
        except Exception:
            ram_total = 0
        try:
            boot_time = psutil.boot_time()
        except Exception:
            boot_time = 0.0

        os_name, os_version, os_build = fut_win.result()
        disks = fut_disks.result()
        gpus = fut_gpus.result()

    return StaticSystemInfo(
        cpu_name=_cpu_name(),
        physical_cores=physical,
        logical_cores=logical,
        max_freq_mhz=max_freq,
        ram_total=ram_total,
        disks=disks,
        os_name=os_name,
        os_version=os_version,
        os_build=os_build,
        architecture=_architecture(),
        hostname=platform.node() or "Unknown",
        boot_time=boot_time,
        gpus=gpus,
    )


def cpu_color(percent: float) -> str:
    from .theme import ACCENT, AMBER, RED

    if percent >= 90:
        return RED
    if percent >= 70:
        return AMBER
    return ACCENT


def memory_color(percent: float) -> str:
    from .theme import AMBER, RED, TEAL

    if percent >= 90:
        return RED
    if percent >= 75:
        return AMBER
    return TEAL
