"""Local network diagnostics: adapters, gateway, latency/loss, and DNS resolution."""

from __future__ import annotations

import ipaddress
import random
import re
import socket
import statistics
import struct
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import psutil

from .hardware import CREATE_NO_WINDOW, run_powershell_json

_VPN_HINTS = (
    "wireguard",
    "openvpn",
    "tailscale",
    "zerotier",
    "anyconnect",
    "nordlynx",
    "nordvpn",
    "protonvpn",
    "mullvad",
    "expressvpn",
    "surfshark",
    "cloudflare warp",
    "tap-windows",
    "wintun",
    "fortinet",
    "pulse secure",
    "globalprotect",
    "vpn",
)

_VIRTUAL_HINTS = (
    "hyper-v",
    "vethernet",
    "vmware",
    "virtualbox",
    "wsl",
    "loopback",
    "bluetooth",
    "teredo",
    "isatap",
    "6to4",
)

PUBLIC_RESOLVERS: tuple[tuple[str, str], ...] = (
    ("Cloudflare", "1.1.1.1"),
    ("Google", "8.8.8.8"),
    ("Quad9", "9.9.9.9"),
)

DEFAULT_DNS_TEST_HOST = "example.com"


@dataclass(frozen=True)
class AdapterInfo:
    name: str
    description: str = ""
    status: str = "Unknown"
    link_speed: str = ""
    ipv4: tuple[str, ...] = field(default_factory=tuple)
    ipv6: tuple[str, ...] = field(default_factory=tuple)
    gateways: tuple[str, ...] = field(default_factory=tuple)
    dns_servers: tuple[str, ...] = field(default_factory=tuple)
    is_vpn: bool = False
    is_virtual: bool = False


@dataclass(frozen=True)
class PingStats:
    target: str
    label: str
    sent: int
    received: int
    loss_percent: float
    min_ms: float | None = None
    avg_ms: float | None = None
    max_ms: float | None = None
    jitter_ms: float | None = None
    error: str = ""


@dataclass(frozen=True)
class DnsCheck:
    resolver_name: str
    resolver_ip: str
    hostname: str
    success: bool
    addresses: tuple[str, ...] = field(default_factory=tuple)
    latency_ms: float | None = None
    error: str = ""


@dataclass(frozen=True)
class NetworkVerdict:
    severity: str  # "live", "warning", "critical"
    title: str
    summary: str
    next_steps: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class WifiInfo:
    connected: bool = False
    ssid: str = ""
    signal_percent: int | None = None
    radio_type: str = ""
    channel: str = ""
    rx_rate_mbps: str = ""
    tx_rate_mbps: str = ""


@dataclass(frozen=True)
class PortCheckResult:
    host: str
    port: int
    reachable: bool
    latency_ms: float | None = None
    error: str = ""


@dataclass(frozen=True)
class TracerouteHop:
    hop: int
    address: str
    rtts_ms: tuple[float, ...] = field(default_factory=tuple)
    timed_out: bool = False


@dataclass(frozen=True)
class ConnectionSummary:
    established: int = 0
    listening: int = 0
    time_wait: int = 0
    bytes_sent: int = 0
    bytes_recv: int = 0


@dataclass(frozen=True)
class NetworkReport:
    target_host: str
    adapters: tuple[AdapterInfo, ...] = field(default_factory=tuple)
    pings: tuple[PingStats, ...] = field(default_factory=tuple)
    dns_checks: tuple[DnsCheck, ...] = field(default_factory=tuple)
    verdict: NetworkVerdict = field(
        default_factory=lambda: NetworkVerdict("info", "Not scanned yet", "")
    )
    wifi: WifiInfo = field(default_factory=WifiInfo)
    connections: ConnectionSummary = field(default_factory=ConnectionSummary)
    collected_at: datetime = field(default_factory=datetime.now)

    @property
    def vpn_detected(self) -> bool:
        return any(adapter.is_vpn and adapter.status.lower() == "up" for adapter in self.adapters)


def _as_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        stripped = value.strip()
        return (stripped,) if stripped else ()
    if isinstance(value, (list, tuple)):
        items: list[str] = []
        for entry in value:
            text = str(entry).strip()
            if text and text not in items:
                items.append(text)
        return tuple(items)
    text = str(value).strip()
    return (text,) if text else ()


def _classify_adapter(name: str, description: str) -> tuple[bool, bool]:
    combined = f"{name} {description}".lower()
    is_vpn = any(hint in combined for hint in _VPN_HINTS)
    is_virtual = is_vpn or any(hint in combined for hint in _VIRTUAL_HINTS)
    return is_vpn, is_virtual


def parse_adapters_payload(payload: Any) -> tuple[AdapterInfo, ...]:
    """Normalize PowerShell network adapter + IP configuration JSON into AdapterInfo objects."""
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return ()

    adapters: list[AdapterInfo] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = str(item.get("Name") or item.get("InterfaceAlias") or "").strip()
        description = str(item.get("Description") or item.get("InterfaceDescription") or "").strip()
        if not name and not description:
            continue
        status = str(item.get("Status") or "Unknown").strip()
        link_speed = str(item.get("LinkSpeed") or "").strip()
        is_vpn, is_virtual = _classify_adapter(name, description)
        adapters.append(
            AdapterInfo(
                name=name or description,
                description=description,
                status=status,
                link_speed=link_speed,
                ipv4=_as_tuple(item.get("IPv4")),
                ipv6=_as_tuple(item.get("IPv6")),
                gateways=_as_tuple(item.get("Gateways")),
                dns_servers=_as_tuple(item.get("DnsServers")),
                is_vpn=is_vpn,
                is_virtual=is_virtual,
            )
        )

    def sort_key(adapter: AdapterInfo) -> tuple[int, int, int, str]:
        up_rank = 0 if adapter.status.lower() == "up" else 1
        gw_rank = 0 if adapter.gateways else 1
        virt_rank = 1 if adapter.is_virtual and not adapter.is_vpn else 0
        return (up_rank, gw_rank, virt_rank, adapter.name.lower())

    adapters.sort(key=sort_key)
    return tuple(adapters)


def collect_adapters() -> tuple[AdapterInfo, ...]:
    """Collect active and configured network adapters via Windows PowerShell CIM/NetTCPIP."""
    script = (
        "$adapters = Get-NetAdapter -ErrorAction SilentlyContinue; "
        "$configs = @{}; "
        "foreach ($c in (Get-NetIPConfiguration -ErrorAction SilentlyContinue)) { "
        "$configs[$c.InterfaceIndex] = $c }; "
        "$out = foreach ($a in $adapters) { "
        "$cfg = $configs[$a.ifIndex]; "
        "$ipv4 = @(); $ipv6 = @(); $gw = @(); $dns = @(); "
        "if ($cfg) { "
        "$ipv4 = @($cfg.IPv4Address | ForEach-Object { $_.IPAddress }); "
        "$ipv6 = @($cfg.IPv6Address | ForEach-Object { $_.IPAddress }); "
        "$gw = @($cfg.IPv4DefaultGateway | ForEach-Object { $_.NextHop }); "
        "$dns = @($cfg.DNSServer | ForEach-Object { $_.ServerAddresses } | Where-Object { $_ }); "
        "} "
        "[PSCustomObject]@{ "
        "Name = $a.Name; "
        "Description = $a.InterfaceDescription; "
        "Status = [string]$a.Status; "
        "LinkSpeed = [string]$a.LinkSpeed; "
        "IPv4 = $ipv4; "
        "IPv6 = $ipv6; "
        "Gateways = $gw; "
        "DnsServers = $dns "
        "} "
        "}; "
        "$out | ConvertTo-Json -Depth 4 -Compress"
    )
    payload = run_powershell_json(script, timeout=15)
    return parse_adapters_payload(payload)


def parse_ping_output(target: str, label: str, output: str, sent: int = 4) -> PingStats:
    """Parse Windows ping.exe output into latency, jitter, and packet-loss stats."""
    text = output or ""
    samples = [
        0.5 if match.group(1) == "<" else float(match.group(2))
        for match in re.finditer(
            r"(?:time|temps|zeit)\s*([=<])\s*(\d+(?:[.,]\d+)?)\s*ms", text, re.I
        )
    ]

    packets_match = re.search(
        r"Sent\s*=\s*(\d+).*?Received\s*=\s*(\d+).*?Lost\s*=\s*(\d+)",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if packets_match:
        parsed_sent = int(packets_match.group(1))
        received = int(packets_match.group(2))
    else:
        parsed_sent = max(sent, len(samples))
        received = len(samples)

    loss_percent = ((parsed_sent - received) / parsed_sent * 100.0) if parsed_sent > 0 else 100.0

    if samples:
        min_ms = min(samples)
        max_ms = max(samples)
        avg_ms = sum(samples) / len(samples)
        jitter_ms = statistics.pstdev(samples) if len(samples) > 1 else 0.0
        return PingStats(
            target=target,
            label=label,
            sent=parsed_sent,
            received=received,
            loss_percent=round(loss_percent, 1),
            min_ms=round(min_ms, 1),
            avg_ms=round(avg_ms, 1),
            max_ms=round(max_ms, 1),
            jitter_ms=round(jitter_ms, 1),
        )

    summary_match = re.search(
        r"Minimum\s*=\s*(\d+)ms,\s*Maximum\s*=\s*(\d+)ms,\s*Average\s*=\s*(\d+)ms",
        text,
        re.IGNORECASE,
    )
    if summary_match:
        return PingStats(
            target=target,
            label=label,
            sent=parsed_sent,
            received=received,
            loss_percent=round(loss_percent, 1),
            min_ms=float(summary_match.group(1)),
            max_ms=float(summary_match.group(2)),
            avg_ms=float(summary_match.group(3)),
            jitter_ms=None,
        )

    error_line = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and any(
            hint in stripped.lower()
            for hint in (
                "timed out",
                "unreachable",
                "could not find",
                "transmit failed",
                "general failure",
            )
        ):
            error_line = stripped
            break

    return PingStats(
        target=target,
        label=label,
        sent=parsed_sent,
        received=received,
        loss_percent=round(loss_percent, 1),
        error=error_line or ("No replies received" if received == 0 else ""),
    )


def run_ping(target: str, label: str, count: int = 4, timeout_ms: int = 1200) -> PingStats:
    """Ping a host or IPv4/IPv6 address using the built-in Windows ping command."""
    try:
        result = subprocess.run(
            ["ping", "-n", str(count), "-w", str(timeout_ms), target],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(6, int(count * (timeout_ms / 1000.0) + 4)),
            creationflags=CREATE_NO_WINDOW,
        )
        combined = f"{result.stdout or ''}\n{result.stderr or ''}"
        return parse_ping_output(target, label, combined, sent=count)
    except subprocess.TimeoutExpired:
        return PingStats(
            target=target,
            label=label,
            sent=count,
            received=0,
            loss_percent=100.0,
            error="Ping timed out",
        )
    except Exception as exc:
        return PingStats(
            target=target,
            label=label,
            sent=count,
            received=0,
            loss_percent=100.0,
            error=str(exc),
        )


def _encode_dns_query(hostname: str, tx_id: int) -> bytes:
    clean = hostname.strip().rstrip(".")
    header = struct.pack("!HHHHHH", tx_id, 0x0100, 1, 0, 0, 0)
    labels = b"".join(
        bytes([len(part.encode("ascii"))]) + part.encode("ascii")
        for part in clean.split(".")
        if part
    )
    return header + labels + b"\x00" + struct.pack("!HH", 1, 1)


def _skip_dns_name(packet: bytes, offset: int) -> int:
    length = len(packet)
    while offset < length:
        size = packet[offset]
        if size == 0:
            return offset + 1
        if (size & 0xC0) == 0xC0:
            return offset + 2
        offset += 1 + size
    return length


def parse_dns_response(packet: bytes, expected_tx_id: int) -> tuple[int, tuple[str, ...]]:
    """Decode an IPv4 A-record DNS UDP response, returning (rcode, addresses)."""
    if len(packet) < 12:
        raise ValueError("Truncated DNS packet")
    tx_id, flags, qdcount, ancount, _, _ = struct.unpack("!HHHHHH", packet[:12])
    if tx_id != expected_tx_id:
        raise ValueError("Mismatched DNS transaction ID")

    rcode = flags & 0x0F
    offset = 12
    for _ in range(qdcount):
        offset = _skip_dns_name(packet, offset)
        offset += 4

    addresses: list[str] = []
    for _ in range(ancount):
        if offset >= len(packet):
            break
        offset = _skip_dns_name(packet, offset)
        if offset + 10 > len(packet):
            break
        rtype, _, _, rdlength = struct.unpack("!HHIH", packet[offset : offset + 10])
        offset += 10
        rdata = packet[offset : offset + rdlength]
        offset += rdlength
        if rtype == 1 and rdlength == 4 and len(rdata) == 4:
            ip_str = str(ipaddress.IPv4Address(rdata))
            if ip_str not in addresses:
                addresses.append(ip_str)
    return rcode, tuple(addresses)


def check_system_dns(hostname: str) -> DnsCheck:
    start = time.perf_counter()
    try:
        infos = socket.getaddrinfo(hostname, None, family=socket.AF_INET, type=socket.SOCK_STREAM)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
        addresses: list[str] = []
        for info in infos:
            ip = str(info[4][0])
            if ip not in addresses:
                addresses.append(ip)
        return DnsCheck(
            resolver_name="System DNS",
            resolver_ip="OS default",
            hostname=hostname,
            success=bool(addresses),
            addresses=tuple(addresses),
            latency_ms=elapsed_ms,
            error="" if addresses else "No A record returned",
        )
    except OSError as exc:
        return DnsCheck(
            resolver_name="System DNS",
            resolver_ip="OS default",
            hostname=hostname,
            success=False,
            error=str(exc),
        )


def check_udp_dns(
    resolver_name: str,
    resolver_ip: str,
    hostname: str,
    timeout: float = 2.0,
) -> DnsCheck:
    tx_id = random.randint(1, 65535)
    try:
        query = _encode_dns_query(hostname, tx_id)
    except Exception as exc:
        return DnsCheck(
            resolver_name=resolver_name,
            resolver_ip=resolver_ip,
            hostname=hostname,
            success=False,
            error=f"Invalid hostname: {exc}",
        )

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    start = time.perf_counter()
    try:
        sock.sendto(query, (resolver_ip, 53))
        data, _ = sock.recvfrom(4096)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
        rcode, addresses = parse_dns_response(data, tx_id)
        if rcode != 0:
            return DnsCheck(
                resolver_name=resolver_name,
                resolver_ip=resolver_ip,
                hostname=hostname,
                success=False,
                latency_ms=elapsed_ms,
                error=f"DNS returned RCODE {rcode}",
            )
        return DnsCheck(
            resolver_name=resolver_name,
            resolver_ip=resolver_ip,
            hostname=hostname,
            success=bool(addresses),
            addresses=addresses,
            latency_ms=elapsed_ms,
            error="" if addresses else "No A record returned",
        )
    except OSError as exc:
        return DnsCheck(
            resolver_name=resolver_name,
            resolver_ip=resolver_ip,
            hostname=hostname,
            success=False,
            error=str(exc),
        )
    finally:
        sock.close()


def sanitize_hostname(raw_host: str) -> str:
    text = (raw_host or "").strip()
    if not text:
        return DEFAULT_DNS_TEST_HOST
    text = re.sub(r"^https?://", "", text, flags=re.IGNORECASE)
    text = text.split("/", 1)[0].split(":", 1)[0].strip()
    return text or DEFAULT_DNS_TEST_HOST


def diagnose_network(
    adapters: tuple[AdapterInfo, ...],
    pings: tuple[PingStats, ...],
    dns_checks: tuple[DnsCheck, ...],
    target_host: str,
) -> NetworkVerdict:
    """Produce a plain-English diagnosis from local network measurements."""
    up_adapters = [a for a in adapters if a.status.lower() == "up"]
    vpn_active = any(a.is_vpn for a in up_adapters)

    if adapters and not up_adapters:
        return NetworkVerdict(
            severity="critical",
            title="No active network adapter",
            summary=(
                "Windows did not report any connected Wi-Fi or Ethernet adapters, so traffic "
                "cannot leave this PC."
            ),
            next_steps=(
                "Check that Wi-Fi or Airplane Mode is not toggled off, or verify the Ethernet cable is seated.",
                "Run the Driver checker tab to see if the network adapter shows a Device Manager error.",
                "Disable and re-enable the adapter in Control Panel > Network Connections.",
            ),
        )

    gateway_pings = [p for p in pings if p.label.lower() == "gateway"]
    internet_pings = [p for p in pings if p.label.lower() != "gateway"]

    if gateway_pings and all(p.received == 0 for p in gateway_pings):
        return NetworkVerdict(
            severity="critical",
            title="Cannot reach your local gateway",
            summary=(
                "Your adapter is active, but ping packets did not reach your router. "
                "The bottleneck is between this PC and your local network."
            ),
            next_steps=(
                "Reconnect to Wi-Fi or reseat the Ethernet cable, then re-run this check.",
                "Restart your router and renew DHCP with: ipconfig /release && ipconfig /renew.",
                "Check if a third-party firewall or VPN kill-switch is blocking local LAN traffic.",
            ),
        )

    if gateway_pings and any(
        p.loss_percent >= 5.0
        or (p.avg_ms is not None and p.avg_ms >= 40.0)
        or (p.jitter_ms is not None and p.jitter_ms >= 20.0)
        for p in gateway_pings
    ):
        return NetworkVerdict(
            severity="warning",
            title="Unstable local connection to router",
            summary=(
                "Packet loss or high jitter appeared on the hop to your local gateway. "
                "Games, calls, and browsing will feel choppy even if your ISP is healthy."
            ),
            next_steps=(
                "Switch from 2.4 GHz Wi-Fi to 5 GHz/6 GHz, move closer to the router, or test Ethernet.",
                "Update your Wi-Fi or Ethernet driver in the Driver checker tab.",
                "Check whether another device on the LAN is saturating your router.",
            ),
        )

    if internet_pings and all(p.received == 0 for p in internet_pings):
        return NetworkVerdict(
            severity="critical",
            title="Gateway reachable, but no internet route",
            summary=(
                "Your PC can talk to the local router, yet ICMP pings to public IP addresses "
                "failed. This usually means an ISP outage, modem drop, or VPN kill-switch."
            ),
            next_steps=(
                "Power-cycle your modem/ONT and check whether other devices on the same Wi-Fi are offline.",
                "If a VPN is installed, disconnect or toggle its kill-switch off to test direct connectivity.",
                "If other devices work, reset Windows network sockets with: netsh winsock reset.",
            ),
        )

    sys_dns = next((d for d in dns_checks if d.resolver_name == "System DNS"), None)
    public_dns = [d for d in dns_checks if d.resolver_name != "System DNS"]

    if sys_dns is not None and not sys_dns.success and any(d.success for d in public_dns):
        working = ", ".join(d.resolver_ip for d in public_dns if d.success)
        return NetworkVerdict(
            severity="warning",
            title="System DNS failed while public resolvers worked",
            summary=(
                f"Direct queries to {working} resolved {target_host}, but Windows' default DNS "
                "resolver failed. Your router or ISP DNS is likely stale or failing."
            ),
            next_steps=(
                "Flush the local DNS cache in a terminal: ipconfig /flushdns.",
                "Set your adapter IPv4 DNS to 1.1.1.1 (Cloudflare) or 8.8.8.8 (Google) in Windows Settings.",
                "If a VPN client is active, reconnect it so its virtual DNS interface refreshes.",
            ),
        )

    if (
        dns_checks
        and all(not d.success for d in dns_checks)
        and any(p.received > 0 for p in internet_pings)
    ):
        return NetworkVerdict(
            severity="warning",
            title=f"DNS resolution failed for {target_host}",
            summary=(
                "Raw IP connectivity works, but none of the tested DNS resolvers returned an address. "
                "Either the domain does not exist or port 53 UDP traffic is blocked."
            ),
            next_steps=(
                "Verify the hostname spelling and try testing a known domain such as example.com.",
                "Check if a firewall, Pi-hole, or corporate proxy blocks direct UDP port 53 queries.",
                "Enable DNS over HTTPS (DoH) in Windows 11 Network settings or your browser.",
            ),
        )

    if any(
        p.loss_percent >= 5.0 or (p.avg_ms is not None and p.avg_ms >= 150.0)
        for p in internet_pings
    ):
        return NetworkVerdict(
            severity="warning",
            title="Elevated internet latency or packet loss",
            summary=(
                "Your local router hop is clean, but packets to public endpoints show loss or high "
                "round-trip delay."
            ),
            next_steps=(
                "Pause cloud backups, game downloads, or streams to see if bandwidth saturation clears.",
                "If a VPN is active, switch to a closer server or compare latency with VPN disconnected.",
                "Contact your ISP if packet loss to 1.1.1.1 / 8.8.8.8 persists on wired Ethernet.",
            ),
        )

    if vpn_active:
        return NetworkVerdict(
            severity="live",
            title="Connection healthy (VPN tunnel active)",
            summary=(
                f"Gateway, public IP routing, and DNS resolution for {target_host} all passed. "
                "A VPN adapter is currently active and may govern your DNS and latency."
            ),
            next_steps=(
                "If a specific site blocks you, pause the VPN briefly to confirm whether the exit IP is filtered.",
            ),
        )

    avg_values = [p.avg_ms for p in internet_pings if p.avg_ms is not None]
    latency_note = f" (avg {min(avg_values):.0f} ms)" if avg_values else ""
    return NetworkVerdict(
        severity="live",
        title="Network connection looks healthy",
        summary=(
            f"Active adapter, gateway reachability, public IP pings{latency_note}, and DNS "
            f"resolution for {target_host} all succeeded with low loss."
        ),
        next_steps=(
            "If only one app or website fails, the remote server or app proxy configuration is likely at fault.",
        ),
    )


def run_network_diagnostics(
    target_host: str = DEFAULT_DNS_TEST_HOST,
    *,
    is_cancelled: Callable[[], bool] | None = None,
) -> NetworkReport:
    """Run local adapter discovery, ping checks, and DNS comparison."""
    host = sanitize_hostname(target_host)
    adapters = collect_adapters()
    if is_cancelled and is_cancelled():
        return NetworkReport(target_host=host, adapters=adapters)

    gateways: list[str] = []
    for adapter in adapters:
        if adapter.status.lower() == "up":
            for gw in adapter.gateways:
                if gw not in gateways:
                    gateways.append(gw)

    ping_targets: list[tuple[str, str]] = []
    if gateways:
        ping_targets.append((gateways[0], "Gateway"))
    ping_targets.extend([("1.1.1.1", "Cloudflare"), ("8.8.8.8", "Google")])

    with ThreadPoolExecutor(max_workers=8) as pool:
        ping_futs = [
            pool.submit(run_ping, target, label, 4, 1200) for target, label in ping_targets
        ]
        dns_futs = [pool.submit(check_system_dns, host)] + [
            pool.submit(check_udp_dns, name, ip, host) for name, ip in PUBLIC_RESOLVERS
        ]
        wifi_fut = pool.submit(collect_wifi_info)
        conn_fut = pool.submit(collect_connection_summary)

        pings = tuple(fut.result() for fut in ping_futs)
        dns_checks = tuple(fut.result() for fut in dns_futs)
        wifi = wifi_fut.result()
        connections = conn_fut.result()

    verdict = diagnose_network(adapters, pings, dns_checks, host)
    return NetworkReport(
        target_host=host,
        adapters=adapters,
        pings=pings,
        dns_checks=dns_checks,
        verdict=verdict,
        wifi=wifi,
        connections=connections,
    )


def parse_wifi_output(output: str) -> WifiInfo:
    """Parse `netsh wlan show interfaces` output."""
    text = output or ""
    if ("state" not in text.lower() or "disconnected" in text.lower()) and not re.search(
        r"State\s*:\s*connected", text, re.IGNORECASE
    ):
        return WifiInfo(connected=False)

    def _field(pattern: str) -> str:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        return match.group(1).strip() if match else ""

    ssid = _field(r"^\s*SSID\s*:\s*(.+)$")
    signal_raw = _field(r"^\s*Signal\s*:\s*(\d+)%")
    radio = _field(r"^\s*Radio type\s*:\s*(.+)$")
    channel = _field(r"^\s*Channel\s*:\s*(.+)$")
    rx = _field(r"^\s*Receive rate \(Mbps\)\s*:\s*(.+)$")
    tx = _field(r"^\s*Transmit rate \(Mbps\)\s*:\s*(.+)$")
    return WifiInfo(
        connected=bool(ssid),
        ssid=ssid,
        signal_percent=int(signal_raw) if signal_raw.isdigit() else None,
        radio_type=radio,
        channel=channel,
        rx_rate_mbps=rx,
        tx_rate_mbps=tx,
    )


def collect_wifi_info() -> WifiInfo:
    try:
        result = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        return parse_wifi_output(result.stdout or "")
    except Exception:
        return WifiInfo(connected=False)


def collect_connection_summary() -> ConnectionSummary:
    established = 0
    listening = 0
    time_wait = 0
    try:
        for conn in psutil.net_connections(kind="inet"):
            if conn.status == psutil.CONN_ESTABLISHED:
                established += 1
            elif conn.status == psutil.CONN_LISTEN:
                listening += 1
            elif conn.status == psutil.CONN_TIME_WAIT:
                time_wait += 1
    except Exception:
        pass

    bytes_sent = 0
    bytes_recv = 0
    try:
        io = psutil.net_io_counters()
        if io is not None:
            bytes_sent = int(io.bytes_sent)
            bytes_recv = int(io.bytes_recv)
    except Exception:
        pass
    return ConnectionSummary(
        established=established,
        listening=listening,
        time_wait=time_wait,
        bytes_sent=bytes_sent,
        bytes_recv=bytes_recv,
    )


def test_tcp_port(host: str, port: int, timeout: float = 2.0) -> PortCheckResult:
    """Test whether a TCP port on a host accepts connections."""
    clean_host = sanitize_hostname(host)
    start = time.perf_counter()
    try:
        with socket.create_connection((clean_host, int(port)), timeout=timeout):
            elapsed = round((time.perf_counter() - start) * 1000, 1)
            return PortCheckResult(
                host=clean_host,
                port=int(port),
                reachable=True,
                latency_ms=elapsed,
            )
    except OSError as exc:
        return PortCheckResult(
            host=clean_host,
            port=int(port),
            reachable=False,
            error=str(exc),
        )


def parse_tracert_output(output: str) -> tuple[TracerouteHop, ...]:
    hops: list[TracerouteHop] = []
    for line in (output or "").splitlines():
        match = re.match(r"^\s*(\d+)\s+(.+)$", line)
        if not match:
            continue
        hop_num = int(match.group(1))
        rest = match.group(2).strip()
        if "request timed out" in rest.lower():
            hops.append(TracerouteHop(hop=hop_num, address="*", timed_out=True))
            continue
        rtts = tuple(
            0.5 if m.group(1) == "<" else float(m.group(2))
            for m in re.finditer(r"(<)?\s*(\d+(?:\.\d+)?)\s*ms", rest, re.IGNORECASE)
        )
        addr_match = re.search(r"([0-9a-fA-F:.]{3,})\s*$", rest)
        addr = addr_match.group(1) if addr_match else rest
        hops.append(TracerouteHop(hop=hop_num, address=addr, rtts_ms=rtts, timed_out=False))
    return tuple(hops)


def run_traceroute(host: str, max_hops: int = 12) -> tuple[TracerouteHop, ...]:
    clean_host = sanitize_hostname(host)
    try:
        result = subprocess.run(
            ["tracert", "-d", "-h", str(max_hops), "-w", "700", clean_host],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            creationflags=CREATE_NO_WINDOW,
        )
        return parse_tracert_output(result.stdout or "")
    except Exception:
        return ()


def format_network_report(report: NetworkReport) -> str:
    """Render a plain-text report suitable for copying to clipboard."""
    lines = [
        f"OpenTrace Network Diagnostics ({report.collected_at.strftime('%Y-%m-%d %H:%M:%S')})",
        f"Verdict: [{report.verdict.severity.upper()}] {report.verdict.title}",
        report.verdict.summary,
        "",
        "Adapters:",
    ]
    for adapter in report.adapters:
        if adapter.status.lower() != "up" and not adapter.ipv4:
            continue
        flags = []
        if adapter.is_vpn:
            flags.append("VPN")
        elif adapter.is_virtual:
            flags.append("Virtual")
        flag_text = f" ({', '.join(flags)})" if flags else ""
        lines.append(
            f"- {adapter.name}{flag_text} [{adapter.status}] "
            f"IPv4={', '.join(adapter.ipv4) or '—'} "
            f"GW={', '.join(adapter.gateways) or '—'} "
            f"DNS={', '.join(adapter.dns_servers) or '—'}"
        )

    lines.append("")
    lines.append("Latency & Packet Loss:")
    for ping in report.pings:
        avg = f"{ping.avg_ms:.1f} ms" if ping.avg_ms is not None else "n/a"
        jitter = f"{ping.jitter_ms:.1f} ms" if ping.jitter_ms is not None else "n/a"
        lines.append(
            f"- {ping.label} ({ping.target}): loss={ping.loss_percent:.0f}% "
            f"avg={avg} jitter={jitter}"
        )

    lines.append("")
    lines.append(f"DNS Resolution ({report.target_host}):")
    for dns in report.dns_checks:
        status = (
            f"OK ({dns.latency_ms:.0f} ms) -> {', '.join(dns.addresses)}"
            if dns.success
            else f"FAIL ({dns.error})"
        )
        lines.append(f"- {dns.resolver_name} [{dns.resolver_ip}]: {status}")

    if report.verdict.next_steps:
        lines.append("")
        lines.append("Next steps:")
        for index, step in enumerate(report.verdict.next_steps, start=1):
            lines.append(f"{index}. {step}")
    return "\n".join(lines)
