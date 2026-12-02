"""System health collectors: disk SMART/reliability, battery health, startup apps, services, and USB."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .hardware import run_powershell_json


@dataclass(frozen=True)
class DiskHealth:
    name: str
    media_type: str = "Unknown"
    bus_type: str = "Unknown"
    size_bytes: int = 0
    health_status: str = "Unknown"
    operational_status: str = "Unknown"
    temperature_c: int | None = None
    wear_percent: int | None = None
    power_on_hours: int | None = None
    read_errors: int | None = None
    write_errors: int | None = None
    status: str = "live"  # "live", "warning", "critical"
    note: str = ""


@dataclass(frozen=True)
class BatteryHealth:
    present: bool = False
    name: str = ""
    charge_percent: int | None = None
    status_text: str = "No battery detected"
    design_capacity_mwh: int | None = None
    full_charge_capacity_mwh: int | None = None
    wear_percent: float | None = None
    health_percent: float | None = None
    cycle_count: int | None = None
    status: str = "neutral"  # "live", "warning", "critical", "neutral"


@dataclass(frozen=True)
class StartupItem:
    name: str
    command: str
    location: str
    enabled: bool = True


@dataclass(frozen=True)
class ServiceEntry:
    name: str
    display_name: str
    state: str
    start_mode: str
    flagged: bool = False


@dataclass(frozen=True)
class UsbDevice:
    name: str
    manufacturer: str = "Unknown"
    status: str = "OK"
    error_code: int = 0
    device_id: str = ""


@dataclass(frozen=True)
class SystemHealthReport:
    disks: tuple[DiskHealth, ...] = field(default_factory=tuple)
    battery: BatteryHealth = field(default_factory=BatteryHealth)
    startup_items: tuple[StartupItem, ...] = field(default_factory=tuple)
    services: tuple[ServiceEntry, ...] = field(default_factory=tuple)
    usb_devices: tuple[UsbDevice, ...] = field(default_factory=tuple)
    collected_at: datetime = field(default_factory=datetime.now)

    @property
    def stopped_auto_services(self) -> tuple[ServiceEntry, ...]:
        return tuple(s for s in self.services if s.flagged)


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_disks_payload(payload: Any) -> tuple[DiskHealth, ...]:
    """Parse combined Get-PhysicalDisk + Get-StorageReliabilityCounter JSON."""
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return ()

    disks: list[DiskHealth] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = str(item.get("FriendlyName") or item.get("Model") or "").strip()
        if not name:
            continue
        health = str(item.get("HealthStatus") or "Unknown").strip()
        op_status = str(item.get("OperationalStatus") or "OK").strip()
        temp = _as_int(item.get("Temperature"))
        wear = _as_int(item.get("Wear"))
        poh = _as_int(item.get("PowerOnHours"))
        read_err = _as_int(item.get("ReadErrorsUncorrected"))
        write_err = _as_int(item.get("WriteErrorsUncorrected"))
        size = _as_int(item.get("Size")) or 0

        status = "live"
        notes: list[str] = []
        health_low = health.lower()
        if health_low in {"unhealthy", "failed"}:
            status = "critical"
            notes.append(f"Drive reports {health} status — back up data immediately")
        elif health_low == "warning":
            status = "warning"
            notes.append("Drive reports Warning health status")

        if read_err and read_err > 0:
            status = "critical"
            notes.append(f"{read_err} uncorrected read error(s)")
        if write_err and write_err > 0:
            status = "critical"
            notes.append(f"{write_err} uncorrected write error(s)")
        if temp is not None and temp >= 70:
            status = "critical" if status == "critical" else "warning"
            notes.append(f"High drive temperature ({temp}°C)")
        elif temp is not None and temp >= 58:
            if status == "live":
                status = "warning"
            notes.append(f"Warm drive temperature ({temp}°C)")
        if wear is not None and wear >= 85:
            if status == "live":
                status = "warning"
            notes.append(f"High SSD wear level ({wear}%)")

        disks.append(
            DiskHealth(
                name=name,
                media_type=str(item.get("MediaType") or "Unknown").strip(),
                bus_type=str(item.get("BusType") or "Unknown").strip(),
                size_bytes=size,
                health_status=health,
                operational_status=op_status,
                temperature_c=temp,
                wear_percent=wear,
                power_on_hours=poh,
                read_errors=read_err,
                write_errors=write_err,
                status=status,
                note="; ".join(notes),
            )
        )
    return tuple(disks)


def parse_battery_payload(payload: Any) -> BatteryHealth:
    """Parse Win32_Battery + root/WMI battery capacity/cycle JSON."""
    if not isinstance(payload, dict) or not payload.get("Present"):
        return BatteryHealth(present=False)

    design = _as_int(payload.get("DesignCapacity"))
    full = _as_int(payload.get("FullChargedCapacity"))
    cycles = _as_int(payload.get("CycleCount"))
    charge = _as_int(payload.get("EstimatedChargeRemaining"))
    name = str(payload.get("Name") or "System Battery").strip()
    status_text = str(payload.get("StatusText") or "Unknown").strip()

    health_pct: float | None = None
    wear_pct: float | None = None
    status = "live"
    if design and full and design > 0:
        health_pct = round(min(100.0, (full / design) * 100.0), 1)
        wear_pct = round(max(0.0, 100.0 - health_pct), 1)
        if health_pct < 50.0:
            status = "critical"
        elif health_pct < 75.0:
            status = "warning"

    return BatteryHealth(
        present=True,
        name=name,
        charge_percent=charge,
        status_text=status_text,
        design_capacity_mwh=design,
        full_charge_capacity_mwh=full,
        wear_percent=wear_pct,
        health_percent=health_pct,
        cycle_count=cycles,
        status=status,
    )


def parse_services_payload(payload: Any) -> tuple[ServiceEntry, ...]:
    """Normalize Win32_Service JSON and flag Automatic services that are not Running."""
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return ()

    _IGNORED_DELAYED_STOPPED = {
        "sppsvc",
        "tiledatamodelsvc",
        "wuauserv",
        "bits",
        "edgeupdate",
        "googleupdater",
        "mapsbroker",
        "cdpsvc",
        "oneSyncSvc",
        "remoteregistry",
    }

    services: list[ServiceEntry] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = str(item.get("Name") or "").strip()
        if not name:
            continue
        display_name = str(item.get("DisplayName") or name).strip()
        state = str(item.get("State") or "Unknown").strip()
        start_mode = str(item.get("StartMode") or "Unknown").strip()
        delayed = bool(item.get("DelayedAutoStart"))

        flagged = (
            start_mode.lower() == "auto"
            and not delayed
            and state.lower() != "running"
            and name.lower() not in _IGNORED_DELAYED_STOPPED
            and not re.match(r".*_[0-9a-f]{4,}$", name, re.IGNORECASE)
        )
        services.append(
            ServiceEntry(
                name=name,
                display_name=display_name,
                state=state,
                start_mode=start_mode,
                flagged=flagged,
            )
        )

    services.sort(
        key=lambda s: (
            0 if s.flagged else 1,
            0 if s.state.lower() == "running" else 1,
            s.display_name.lower(),
        )
    )
    return tuple(services)


def parse_usb_payload(payload: Any) -> tuple[UsbDevice, ...]:
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return ()

    devices: list[UsbDevice] = []
    seen: set[str] = set()
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = str(item.get("Name") or "").strip()
        dev_id = str(item.get("DeviceID") or "").strip()
        if not name or dev_id.lower() in seen:
            continue
        seen.add(dev_id.lower() or name.lower())
        err = _as_int(item.get("ConfigManagerErrorCode")) or 0
        status = str(item.get("Status") or ("Error" if err else "OK")).strip()
        devices.append(
            UsbDevice(
                name=name,
                manufacturer=str(item.get("Manufacturer") or "Unknown").strip() or "Unknown",
                status=status,
                error_code=err,
                device_id=dev_id,
            )
        )
    devices.sort(key=lambda d: (0 if d.error_code else 1, d.name.lower()))
    return tuple(devices)


def collect_registry_startup_items() -> tuple[StartupItem, ...]:
    """Read Windows Run registry keys (HKCU and HKLM) locally."""
    items: list[StartupItem] = []
    try:
        import winreg
    except ImportError:
        return ()

    targets = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKCU Run"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKLM Run"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run",
            "HKLM Run (32-bit)",
        ),
    )
    for root, path, location in targets:
        try:
            with winreg.OpenKey(root, path) as key:
                index = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    index += 1
                    items.append(
                        StartupItem(
                            name=str(name),
                            command=str(value),
                            location=location,
                            enabled=True,
                        )
                    )
        except OSError:
            continue
    items.sort(key=lambda s: s.name.lower())
    return tuple(items)


def collect_system_health() -> SystemHealthReport:
    """Collect disk SMART, battery health, services, USB devices, and startup apps."""
    script = (
        "$disks = @(Get-PhysicalDisk -ErrorAction SilentlyContinue | ForEach-Object { "
        "$rel = $_ | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue; "
        "[PSCustomObject]@{ "
        "FriendlyName = $_.FriendlyName; "
        "MediaType = [string]$_.MediaType; "
        "BusType = [string]$_.BusType; "
        "Size = $_.Size; "
        "HealthStatus = [string]$_.HealthStatus; "
        "OperationalStatus = [string]$_.OperationalStatus; "
        "Temperature = if ($rel) { $rel.Temperature } else { $null }; "
        "Wear = if ($rel) { $rel.Wear } else { $null }; "
        "PowerOnHours = if ($rel) { $rel.PowerOnHours } else { $null }; "
        "ReadErrorsUncorrected = if ($rel) { $rel.ReadErrorsUncorrected } else { $null }; "
        "WriteErrorsUncorrected = if ($rel) { $rel.WriteErrorsUncorrected } else { $null } "
        "} }); "
        "$bat = Get-CimInstance -ClassName Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1; "
        "$batStatic = Get-CimInstance -Namespace root\\WMI -ClassName BatteryStaticData -ErrorAction SilentlyContinue | Select-Object -First 1; "
        "$batFull = Get-CimInstance -Namespace root\\WMI -ClassName BatteryFullChargedCapacity -ErrorAction SilentlyContinue | Select-Object -First 1; "
        "$batCycle = Get-CimInstance -Namespace root\\WMI -ClassName BatteryCycleCount -ErrorAction SilentlyContinue | Select-Object -First 1; "
        "$batObj = if ($bat) { [PSCustomObject]@{ "
        "Present = $true; "
        "Name = $bat.Name; "
        "EstimatedChargeRemaining = $bat.EstimatedChargeRemaining; "
        "StatusText = switch ([int]$bat.BatteryStatus) { 1 {'Discharging'} 2 {'AC Connected'} 3 {'Fully Charged'} 6 {'Charging'} default {'Active'} }; "
        "DesignCapacity = if ($batStatic) { $batStatic.DesignedCapacity } else { $bat.DesignCapacity }; "
        "FullChargedCapacity = if ($batFull) { $batFull.FullChargedCapacity } else { $bat.FullChargeCapacity }; "
        "CycleCount = if ($batCycle) { $batCycle.CycleCount } else { $null } "
        "} } else { [PSCustomObject]@{ Present = $false } }; "
        "$svcs = @(Get-CimInstance -ClassName Win32_Service -ErrorAction SilentlyContinue | "
        "Select-Object Name,DisplayName,State,StartMode,DelayedAutoStart); "
        "$usb = @(Get-CimInstance -ClassName Win32_PnPEntity -ErrorAction SilentlyContinue | "
        "Where-Object { $_.PNPClass -eq 'USB' -or $_.DeviceID -like 'USB*' } | "
        "Select-Object Name,Manufacturer,Status,ConfigManagerErrorCode,DeviceID); "
        "[PSCustomObject]@{ Disks = $disks; Battery = $batObj; Services = $svcs; Usb = $usb } | "
        "ConvertTo-Json -Depth 4 -Compress"
    )
    payload = run_powershell_json(script, timeout=30)
    if not isinstance(payload, dict):
        payload = {}

    return SystemHealthReport(
        disks=parse_disks_payload(payload.get("Disks")),
        battery=parse_battery_payload(payload.get("Battery")),
        startup_items=collect_registry_startup_items(),
        services=parse_services_payload(payload.get("Services")),
        usb_devices=parse_usb_payload(payload.get("Usb")),
    )
