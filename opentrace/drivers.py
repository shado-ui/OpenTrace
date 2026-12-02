"""Read-only Windows driver inventory, Device Manager error detection, and aging checks."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from .hardware import run_powershell_json

_CONFIG_MANAGER_ERRORS: dict[int, str] = {
    1: "Device is not configured correctly (Code 1)",
    3: "Driver may be corrupted or system is low on memory (Code 3)",
    10: "Device cannot start (Code 10)",
    12: "Not enough free resources for this device (Code 12)",
    14: "Restart required to complete device changes (Code 14)",
    18: "Reinstall the drivers for this device (Code 18)",
    19: "Registry configuration for this device is damaged (Code 19)",
    22: "Device is disabled in Device Manager (Code 22)",
    24: "Device is missing or drivers are not installed (Code 24)",
    28: "Drivers for this device are not installed (Code 28)",
    31: "Windows cannot load the drivers required for this device (Code 31)",
    37: "Windows cannot initialize the device driver (Code 37)",
    39: "Driver may be corrupted or missing (Code 39)",
    43: "Windows stopped this device because it reported problems (Code 43)",
    45: "Hardware device is currently not connected (Code 45)",
    47: "Device prepared for safe removal (Code 47)",
    52: "Windows cannot verify the digital signature for this driver (Code 52)",
}

_WINDOWS_INBOX_PLACEHOLDER_DATE = "2006-06-21"


@dataclass(frozen=True)
class DriverEntry:
    name: str
    category: str
    manufacturer: str = "Unknown"
    provider: str = "Unknown"
    version: str = "Unknown"
    driver_date: str = "Unknown"
    age_days: int | None = None
    is_signed: bool | None = None
    signer: str = ""
    inf_name: str = ""
    device_id: str = ""
    error_code: int = 0
    status: str = "ok"  # "critical", "warning", "info", "ok"
    flag_reason: str = ""
    recommendation: str = ""


@dataclass(frozen=True)
class DriverReport:
    drivers: tuple[DriverEntry, ...] = field(default_factory=tuple)
    collected_at: datetime = field(default_factory=datetime.now)

    @property
    def total_count(self) -> int:
        return len(self.drivers)

    @property
    def error_count(self) -> int:
        return sum(1 for d in self.drivers if d.error_code != 0)

    @property
    def flagged_count(self) -> int:
        return sum(1 for d in self.drivers if d.status in {"critical", "warning"})

    @property
    def unsigned_count(self) -> int:
        return sum(1 for d in self.drivers if d.is_signed is False)


def parse_cim_date(raw: Any) -> str:
    if not raw:
        return "Unknown"
    text = str(raw).strip()
    match = re.search(r"Date\((\d+)\)", text)
    if match:
        try:
            return datetime.fromtimestamp(int(match.group(1)) / 1000).strftime("%Y-%m-%d")
        except Exception:
            return "Unknown"
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        return match.group(0)
    match = re.match(r"(\d{4})(\d{2})(\d{2})", text)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    return "Unknown"


def categorize_driver(device_class: str, device_name: str) -> str:
    cls = (device_class or "").strip().upper()
    name = (device_name or "").lower()
    if cls == "DISPLAY":
        return "GPU"
    if cls == "NET" or any(k in name for k in ("wi-fi", "wifi", "ethernet", "gigabit", "wireless")):
        return "Network"
    if cls in {"SCSIADAPTER", "HDC", "DISKDRIVE", "NVME"} or "nvme" in name:
        return "Storage"
    if cls in {"MEDIA", "AUDIOENDPOINT", "SOUND"} or "audio" in name:
        return "Audio"
    if cls == "BLUETOOTH" or "bluetooth" in name:
        return "Bluetooth"
    if cls in {"USB", "SYSTEM", "HIDCLASS", "PORTS", "KEYBOARD", "MOUSE"}:
        return "USB & Chipset"
    return "Other"


def _compute_age_days(driver_date: str, today: date | None = None) -> int | None:
    if not driver_date or driver_date == "Unknown":
        return None
    try:
        parsed = date.fromisoformat(driver_date)
    except ValueError:
        return None
    ref = today or date.today()
    return max(0, (ref - parsed).days)


def _is_microsoft_inbox(manufacturer: str, provider: str, driver_date: str) -> bool:
    combined = f"{manufacturer} {provider}".lower()
    is_ms = "microsoft" in combined or "standard" in combined
    return is_ms and driver_date == _WINDOWS_INBOX_PLACEHOLDER_DATE


def evaluate_driver(
    *,
    name: str,
    category: str,
    manufacturer: str,
    provider: str,
    driver_date: str,
    is_signed: bool | None,
    error_code: int,
    today: date | None = None,
) -> tuple[str, str, str, int | None]:
    """Return (status, flag_reason, recommendation, age_days)."""
    age_days = _compute_age_days(driver_date, today=today)

    if error_code:
        desc = _CONFIG_MANAGER_ERRORS.get(
            error_code, f"Device Manager reported error code {error_code}"
        )
        if error_code == 22:
            rec = "Right-click the device in Device Manager and choose Enable device."
        elif error_code == 28:
            rec = "Install the official driver from the motherboard, laptop, or GPU vendor."
        elif error_code == 43:
            rec = (
                "Reinstall or clean-install the driver (use DDU for GPUs), or test the device "
                "on another port/PC to rule out hardware failure."
            )
        elif error_code == 52:
            rec = "Install a WHQL-signed driver release from the hardware manufacturer."
        else:
            rec = "Open Device Manager > Properties to inspect the status, then update or roll back the driver."
        return "critical", desc, rec, age_days

    if is_signed is False:
        return (
            "warning",
            "Driver is not digitally signed",
            "Replace with a signed WHQL driver from the device manufacturer if stability issues occur.",
            age_days,
        )

    if _is_microsoft_inbox(manufacturer, provider, driver_date):
        return "ok", "", "", age_days

    is_ms_provider = "microsoft" in f"{manufacturer} {provider}".lower()
    if age_days is not None and not is_ms_provider:
        years = age_days / 365.25
        if category in {"GPU", "Network", "Audio", "Storage", "Bluetooth"} and age_days >= 730:
            return (
                "warning",
                f"{category} driver is {years:.1f} years old ({driver_date})",
                f"Check the {manufacturer or 'hardware'} support page or Windows Update for a newer {category.lower()} driver.",
                age_days,
            )
        if category == "USB & Chipset" and age_days >= 1095:
            return (
                "info",
                f"Chipset/USB driver is {years:.1f} years old ({driver_date})",
                "If you experience USB drops or sleep issues, check your motherboard/laptop vendor for chipset updates.",
                age_days,
            )

    return "ok", "", "", age_days


def parse_drivers_payload(payload: Any, today: date | None = None) -> tuple[DriverEntry, ...]:
    """Normalize combined Win32_PnPSignedDriver + Win32_PnPEntity error payload."""
    if not isinstance(payload, dict):
        return ()

    raw_drivers = payload.get("Drivers") or []
    if isinstance(raw_drivers, dict):
        raw_drivers = [raw_drivers]
    raw_errors = payload.get("Errors") or []
    if isinstance(raw_errors, dict):
        raw_errors = [raw_errors]

    error_by_id: dict[str, int] = {}
    for err in raw_errors:
        if not isinstance(err, dict):
            continue
        dev_id = str(err.get("DeviceID") or "").strip().lower()
        try:
            code = int(err.get("ConfigManagerErrorCode") or 0)
        except (TypeError, ValueError):
            code = 0
        if dev_id and code:
            error_by_id[dev_id] = code

    entries: list[DriverEntry] = []
    seen_keys: set[tuple[str, str]] = set()
    for item in raw_drivers:
        if not isinstance(item, dict):
            continue
        name = str(item.get("DeviceName") or item.get("FriendlyName") or "").strip()
        if not name:
            continue
        version = str(item.get("DriverVersion") or "Unknown").strip()
        dev_id = str(item.get("DeviceID") or "").strip()
        dedup_key = (dev_id.lower() or name.lower(), version)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        device_class = str(item.get("DeviceClass") or "").strip()
        category = categorize_driver(device_class, name)
        manufacturer = str(item.get("Manufacturer") or "Unknown").strip() or "Unknown"
        provider = str(item.get("DriverProviderName") or manufacturer).strip() or "Unknown"
        driver_date = parse_cim_date(item.get("DriverDate"))
        raw_signed = item.get("IsSigned")
        is_signed = bool(raw_signed) if raw_signed is not None else None
        error_code = error_by_id.get(dev_id.lower(), 0)

        status, flag_reason, recommendation, age_days = evaluate_driver(
            name=name,
            category=category,
            manufacturer=manufacturer,
            provider=provider,
            driver_date=driver_date,
            is_signed=is_signed,
            error_code=error_code,
            today=today,
        )

        entries.append(
            DriverEntry(
                name=name,
                category=category,
                manufacturer=manufacturer,
                provider=provider,
                version=version,
                driver_date=driver_date,
                age_days=age_days,
                is_signed=is_signed,
                signer=str(item.get("Signer") or "").strip(),
                inf_name=str(item.get("InfName") or "").strip(),
                device_id=dev_id,
                error_code=error_code,
                status=status,
                flag_reason=flag_reason,
                recommendation=recommendation,
            )
        )

    severity_rank = {"critical": 0, "warning": 1, "info": 2, "ok": 3}
    category_rank = {
        "GPU": 0,
        "Network": 1,
        "Storage": 2,
        "Audio": 3,
        "Bluetooth": 4,
        "USB & Chipset": 5,
        "Other": 6,
    }
    entries.sort(
        key=lambda d: (
            severity_rank.get(d.status, 9),
            category_rank.get(d.category, 9),
            d.name.lower(),
        )
    )
    return tuple(entries)


def collect_drivers() -> DriverReport:
    """Scan installed PnP drivers and Device Manager error codes locally."""
    script = (
        "$drivers = Get-CimInstance -ClassName Win32_PnPSignedDriver -ErrorAction SilentlyContinue | "
        "Where-Object { $_.DeviceName -or $_.FriendlyName } | "
        "Select-Object DeviceName,FriendlyName,DriverVersion,DriverDate,Manufacturer,"
        "DriverProviderName,DeviceClass,InfName,IsSigned,Signer,DeviceID; "
        "$errors = Get-CimInstance -ClassName Win32_PnPEntity -ErrorAction SilentlyContinue | "
        "Where-Object { $_.ConfigManagerErrorCode -ne 0 } | "
        "Select-Object DeviceID,ConfigManagerErrorCode; "
        "[PSCustomObject]@{ Drivers = @($drivers); Errors = @($errors) } | "
        "ConvertTo-Json -Depth 4 -Compress"
    )
    payload = run_powershell_json(script, timeout=30)
    return DriverReport(drivers=parse_drivers_payload(payload))


def format_drivers_report(report: DriverReport, *, only_flagged: bool = False) -> str:
    """Create a plain-text/Markdown report of drivers for support threads."""
    rows = [
        d for d in report.drivers if not only_flagged or d.status in {"critical", "warning", "info"}
    ]
    lines = [
        f"# OpenTrace Driver Report ({report.collected_at.strftime('%Y-%m-%d %H:%M:%S')})",
        f"- Total drivers scanned: {report.total_count}",
        f"- Flagged (attention needed): {report.flagged_count}",
        f"- Device Manager errors: {report.error_count}",
        f"- Unsigned drivers: {report.unsigned_count}",
        "",
        "| Status | Category | Device | Version | Date | Note |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for driver in rows:
        note = driver.flag_reason or ("Signed" if driver.is_signed else "OK")
        lines.append(
            f"| {driver.status.upper()} | {driver.category} | {driver.name} | "
            f"{driver.version} | {driver.driver_date} | {note} |"
        )
    return "\n".join(lines)


_VENDOR_URLS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("nvidia",), "NVIDIA Drivers", "https://www.nvidia.com/Download/index.aspx"),
    (
        ("advanced micro devices", "amd", "radeon"),
        "AMD Drivers & Support",
        "https://www.amd.com/en/support",
    ),
    (
        ("intel",),
        "Intel Download Center",
        "https://www.intel.com/content/www/us/en/download-center/home.html",
    ),
    (("realtek",), "Realtek Downloads", "https://www.realtek.com/Download/List?cate_id=584"),
    (("asus", "asustek"), "ASUS Support", "https://www.asus.com/support/download-center/"),
    (("lenovo",), "Lenovo Support", "https://pcsupport.lenovo.com/"),
    (("dell",), "Dell Support", "https://www.dell.com/support/home/"),
    (("hp", "hewlett"), "HP Support", "https://support.hp.com/drivers"),
    (("msi", "micro-star"), "MSI Support", "https://www.msi.com/support/download"),
    (("gigabyte",), "GIGABYTE Support", "https://www.gigabyte.com/Support"),
    (("qualcomm", "atheros"), "Qualcomm Support", "https://www.qualcomm.com/support"),
    (("broadcom",), "Broadcom Support", "https://www.broadcom.com/support/download-search"),
    (
        ("samsung",),
        "Samsung SSD & Drivers",
        "https://semiconductor.samsung.com/consumer-storage/support/tools/",
    ),
    (("logitech",), "Logitech Support", "https://support.logi.com/"),
)


def vendor_support_url(manufacturer: str, device_name: str = "") -> tuple[str, str] | None:
    """Return (label, official_url) for known hardware manufacturers."""
    haystack = f"{manufacturer} {device_name}".lower()
    for keywords, label, url in _VENDOR_URLS:
        if any(kw in haystack for kw in keywords):
            return label, url
    return None
