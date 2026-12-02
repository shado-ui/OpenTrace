"""Fix verification engine: re-run targeted diagnostics after a user applies a fix."""

from __future__ import annotations

from dataclasses import dataclass

from .drivers import collect_drivers
from .hardware import run_powershell_json
from .network import (
    DEFAULT_DNS_TEST_HOST,
    check_system_dns,
    check_udp_dns,
    run_network_diagnostics,
)

_VERIFIABLE_ERRORS: dict[str, tuple[str, str]] = {
    "dns_resolution": ("dns", "Re-test Windows DNS & 1.1.1.1 resolution"),
    "connection_failed": ("network", "Re-run network gateway, ping, and DNS check"),
    "windows_update_network": ("network", "Re-run network connectivity & DNS check"),
    "windows_update_service_disabled": (
        "service",
        "Verify Windows Update (wuauserv) & BITS service status",
    ),
    "usb_device_descriptor_failed": (
        "driver",
        "Re-scan Device Manager for Code 43 / device errors",
    ),
}


@dataclass(frozen=True)
class VerificationResult:
    check_type: str
    resolved: bool
    status: str  # "resolved", "failing", "inconclusive"
    headline: str
    detail: str


def verification_action_for(entry_id: str) -> tuple[str, str] | None:
    """Return (check_type, button_label) if an error entry supports automatic verification."""
    return _VERIFIABLE_ERRORS.get(entry_id)


def verify_dns(hostname: str = DEFAULT_DNS_TEST_HOST) -> VerificationResult:
    sys_check = check_system_dns(hostname)
    cf_check = check_udp_dns("Cloudflare", "1.1.1.1", hostname)
    if sys_check.success:
        ips = ", ".join(sys_check.addresses[:2])
        return VerificationResult(
            check_type="dns",
            resolved=True,
            status="resolved",
            headline="DNS resolution is working",
            detail=f"Windows System DNS resolved {hostname} to {ips} in {sys_check.latency_ms} ms.",
        )
    if cf_check.success:
        return VerificationResult(
            check_type="dns",
            resolved=False,
            status="failing",
            headline="System DNS is still failing",
            detail=(
                f"Cloudflare (1.1.1.1) resolved {hostname}, but System DNS returned: "
                f"{sys_check.error or 'no result'}. Try switching adapter DNS to 1.1.1.1."
            ),
        )
    return VerificationResult(
        check_type="dns",
        resolved=False,
        status="failing",
        headline="Both System DNS and 1.1.1.1 failed",
        detail=f"DNS queries for {hostname} failed ({sys_check.error or 'unreachable'}).",
    )


def verify_network(hostname: str = DEFAULT_DNS_TEST_HOST) -> VerificationResult:
    report = run_network_diagnostics(hostname)
    resolved = report.verdict.severity == "live"
    return VerificationResult(
        check_type="network",
        resolved=resolved,
        status="resolved" if resolved else "failing",
        headline=report.verdict.title,
        detail=report.verdict.summary,
    )


def verify_drivers(device_filter: str = "") -> VerificationResult:
    report = collect_drivers()
    target = device_filter.strip().lower()
    errored = [
        d
        for d in report.drivers
        if d.error_code != 0
        and (not target or target in d.name.lower() or target in d.device_id.lower())
    ]
    if not errored:
        scope = f"matching '{device_filter}'" if target else "across all scanned PnP devices"
        return VerificationResult(
            check_type="driver",
            resolved=True,
            status="resolved",
            headline="No Device Manager errors detected",
            detail=f"Verified {report.total_count} drivers {scope}; all report ConfigManagerErrorCode = 0.",
        )
    names = ", ".join(f"{d.name} (Code {d.error_code})" for d in errored[:3])
    return VerificationResult(
        check_type="driver",
        resolved=False,
        status="failing",
        headline=f"{len(errored)} device error(s) still active",
        detail=f"Still reporting errors: {names}.",
    )


def verify_windows_update_services() -> VerificationResult:
    payload = run_powershell_json(
        "Get-Service -Name wuauserv,bits -ErrorAction SilentlyContinue | "
        "Select-Object Name,Status,StartType | ConvertTo-Json -Compress",
        timeout=10,
    )
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list) or not payload:
        return VerificationResult(
            check_type="service",
            resolved=False,
            status="inconclusive",
            headline="Could not read Windows Update service status",
            detail="PowerShell Get-Service returned no data.",
        )

    disabled = [s.get("Name") for s in payload if str(s.get("StartType", "")).lower() == "disabled"]
    if disabled:
        return VerificationResult(
            check_type="service",
            resolved=False,
            status="failing",
            headline="Required update service is still Disabled",
            detail=f"Disabled service(s): {', '.join(str(x) for x in disabled)}. Set Startup type to Manual in services.msc.",
        )
    summary = ", ".join(
        f"{s.get('Name')}={s.get('Status')} ({s.get('StartType')})" for s in payload
    )
    return VerificationResult(
        check_type="service",
        resolved=True,
        status="resolved",
        headline="Windows Update services are enabled",
        detail=f"Verified service state: {summary}.",
    )


def run_verification(check_type: str, target: str = "") -> VerificationResult:
    if check_type == "dns":
        return verify_dns(target or DEFAULT_DNS_TEST_HOST)
    if check_type == "network":
        return verify_network(target or DEFAULT_DNS_TEST_HOST)
    if check_type == "driver":
        return verify_drivers(target)
    if check_type == "service":
        return verify_windows_update_services()
    return VerificationResult(
        check_type=check_type,
        resolved=False,
        status="inconclusive",
        headline="Unsupported verification type",
        detail=f"No automatic verifier is registered for '{check_type}'.",
    )
