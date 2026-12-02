"""Network Optimizer: DNS benchmarking/switching, DNS cache, TCP/MTU inspection, profiles, and rollback."""

from __future__ import annotations

import re
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .hardware import CREATE_NO_WINDOW
from .network import (
    DEFAULT_DNS_TEST_HOST,
    AdapterInfo,
    DnsCheck,
    check_system_dns,
    check_udp_dns,
    collect_adapters,
)
from .optimizer_history import (
    OptimizationProposal,
    OptimizationRecord,
    OptimizerHistoryStore,
)

DNS_PROVIDERS: dict[str, tuple[str, tuple[str, ...]]] = {
    "cloudflare": ("Cloudflare (1.1.1.1)", ("1.1.1.1", "1.0.0.1")),
    "google": ("Google (8.8.8.8)", ("8.8.8.8", "8.8.4.4")),
    "quad9": ("Quad9 (9.9.9.9)", ("9.9.9.9", "149.112.112.112")),
    "dhcp": ("Automatic (DHCP)", ()),
}

NETWORK_PROFILES: tuple[tuple[str, str, str], ...] = (
    (
        "default",
        "Default Windows",
        "Restores automatic DHCP DNS and keeps Windows TCP Receive Window Auto-Tuning at Normal.",
    ),
    (
        "dns",
        "DNS Optimization",
        "Switches the primary active adapter to the fastest tested public resolver (Cloudflare 1.1.1.1) and flushes DNS cache.",
    ),
    (
        "wifi_stability",
        "Wi-Fi Stability",
        "Flushes stale DNS cache, ensures TCP Auto-Tuning Normal, and highlights local router jitter.",
    ),
    (
        "ethernet",
        "Ethernet Diagnostics",
        "Validates 1500-byte standard MTU, TCP Auto-Tuning Normal, and clean wired DNS.",
    ),
    (
        "low_latency",
        "Gaming-Neutral Low-Latency",
        "Removes local DNS overhead and ensures TCP Auto-Tuning Normal without unsafe registry/Nagle hacks.",
    ),
)


@dataclass(frozen=True)
class DnsCacheSummary:
    entry_count: int = 0
    sample_names: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class TcpGlobalConfig:
    autotuning_level: str = "unknown"
    ecn_capability: str = "unknown"
    timestamps: str = "unknown"
    rss: str = "unknown"


@dataclass(frozen=True)
class MtuInterface:
    name: str
    mtu: int
    state: str


@dataclass(frozen=True)
class SpeedTestResult:
    success: bool
    download_mbps: float | None = None
    bytes_fetched: int = 0
    elapsed_sec: float = 0.0
    error: str = ""


@dataclass(frozen=True)
class NetworkScanSnapshot:
    primary_adapter: AdapterInfo | None
    dns_cache: DnsCacheSummary
    tcp_global: TcpGlobalConfig
    mtu_interfaces: tuple[MtuInterface, ...]
    dns_benchmarks: tuple[DnsCheck, ...]
    network_score: int
    proposals: tuple[OptimizationProposal, ...]


@dataclass(frozen=True)
class ApplyOutcome:
    success: bool
    dry_run: bool
    message: str
    record: OptimizationRecord | None = None


def parse_dns_cache_output(output: str) -> DnsCacheSummary:
    names: list[str] = []
    for line in (output or "").splitlines():
        match = re.match(r"^\s*Record Name\s*[\.:]+\s*(.+)$", line, re.IGNORECASE)
        if match:
            name = match.group(1).strip()
            if name and name not in names:
                names.append(name)
    return DnsCacheSummary(entry_count=len(names), sample_names=tuple(names[:8]))


def inspect_dns_cache() -> DnsCacheSummary:
    try:
        res = subprocess.run(
            ["ipconfig", "/displaydns"],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
            creationflags=CREATE_NO_WINDOW,
        )
        return parse_dns_cache_output(res.stdout or "")
    except Exception:
        return DnsCacheSummary()


def parse_tcp_global_output(output: str) -> TcpGlobalConfig:
    text = output or ""

    def _val(pattern: str) -> str:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        return match.group(1).strip() if match else "unknown"

    return TcpGlobalConfig(
        autotuning_level=_val(r"Receive Window Auto-Tuning Level\s*:\s*(.+)$"),
        ecn_capability=_val(r"ECN Capability\s*:\s*(.+)$"),
        timestamps=_val(r"RFC 1323 Timestamps\s*:\s*(.+)$"),
        rss=_val(r"Receive-Side Scaling State\s*:\s*(.+)$"),
    )


def inspect_tcp_global() -> TcpGlobalConfig:
    try:
        res = subprocess.run(
            ["netsh", "int", "tcp", "show", "global"],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
            creationflags=CREATE_NO_WINDOW,
        )
        return parse_tcp_global_output(res.stdout or "")
    except Exception:
        return TcpGlobalConfig()


def parse_mtu_output(output: str) -> tuple[MtuInterface, ...]:
    interfaces: list[MtuInterface] = []
    for line in (output or "").splitlines():
        match = re.match(r"^\s*(\d+)\s+\d+\s+\d+\s+(\w+)\s+(.+)$", line)
        if match:
            interfaces.append(
                MtuInterface(
                    name=match.group(3).strip(),
                    mtu=int(match.group(1)),
                    state=match.group(2).strip(),
                )
            )
    return tuple(interfaces)


def inspect_mtu() -> tuple[MtuInterface, ...]:
    try:
        res = subprocess.run(
            ["netsh", "interface", "ipv4", "show", "subinterfaces"],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
            creationflags=CREATE_NO_WINDOW,
        )
        return parse_mtu_output(res.stdout or "")
    except Exception:
        return ()


def benchmark_dns(hostname: str = DEFAULT_DNS_TEST_HOST) -> tuple[DnsCheck, ...]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(check_system_dns, hostname)] + [
            pool.submit(check_udp_dns, DNS_PROVIDERS[key][0], DNS_PROVIDERS[key][1][0], hostname)
            for key in ("cloudflare", "google", "quad9")
        ]
        return tuple(f.result() for f in futs)


def run_speed_test(byte_count: int = 4_000_000, timeout: float = 8.0) -> SpeedTestResult:
    """Optional user-initiated HTTPS download throughput measurement."""
    url = f"https://speed.cloudflare.com/__down?bytes={int(byte_count)}"
    req = urllib.request.Request(url, headers={"User-Agent": "OpenTrace-SpeedTest/0.5"})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        elapsed = max(0.01, time.perf_counter() - start)
        mbps = round((len(data) * 8) / (elapsed * 1_000_000), 2)
        return SpeedTestResult(
            success=True,
            download_mbps=mbps,
            bytes_fetched=len(data),
            elapsed_sec=round(elapsed, 2),
        )
    except Exception as exc:
        return SpeedTestResult(success=False, error=str(exc))


def build_network_proposals(
    *,
    primary_adapter: AdapterInfo | None,
    dns_cache: DnsCacheSummary,
    tcp_global: TcpGlobalConfig,
    mtu_interfaces: tuple[MtuInterface, ...],
    dns_benchmarks: tuple[DnsCheck, ...],
) -> tuple[int, tuple[OptimizationProposal, ...]]:
    """Analyze network state and return (health_score, proposals)."""
    proposals: list[OptimizationProposal] = []
    score = 100

    sys_dns = next((d for d in dns_benchmarks if d.resolver_name == "System DNS"), None)
    public_ok = [d for d in dns_benchmarks if d.resolver_name != "System DNS" and d.success]
    fastest_public = min(
        public_ok,
        key=lambda d: d.latency_ms if d.latency_ms is not None else 9999.0,
        default=None,
    )

    if primary_adapter is None:
        score -= 40
    else:
        if sys_dns is not None and not sys_dns.success and fastest_public is not None:
            score -= 25
        elif (
            sys_dns is not None
            and sys_dns.latency_ms is not None
            and fastest_public is not None
            and fastest_public.latency_ms is not None
            and sys_dns.latency_ms - fastest_public.latency_ms >= 20.0
        ):
            score -= 10

        already_cloudflare = "1.1.1.1" in primary_adapter.dns_servers
        if not already_cloudflare:
            current_dns = ", ".join(primary_adapter.dns_servers) or "Automatic (DHCP)"
            proposals.append(
                OptimizationProposal(
                    action_id="switch_dns_cloudflare",
                    module="network",
                    title=f"Switch {primary_adapter.name} DNS to Cloudflare (1.1.1.1 / 1.0.0.1)",
                    risk="low",
                    explanation=(
                        "Replaces ISP/router DNS forwarding on this adapter with Cloudflare resolvers. "
                        "Improves lookup reliability when ISP DNS is slow or failing. Fully reversible."
                    ),
                    command_preview=(
                        f'netsh interface ip set dns name="{primary_adapter.name}" static 1.1.1.1 primary'
                    ),
                    reversible=True,
                    compatible=True,
                    current_value=current_dns,
                    proposed_value="1.1.1.1, 1.0.0.1",
                    params={
                        "adapter": primary_adapter.name,
                        "provider": "cloudflare",
                        "previous_dns": list(primary_adapter.dns_servers),
                    },
                )
            )

    if dns_cache.entry_count >= 1:
        proposals.append(
            OptimizationProposal(
                action_id="flush_dns_cache",
                module="network",
                title=f"Flush Windows DNS resolver cache ({dns_cache.entry_count} cached names)",
                risk="low",
                explanation=(
                    "Clears stale or poisoned local DNS entries so Windows fetches fresh records. "
                    "Safe and non-disruptive; cache repopulates automatically as you browse."
                ),
                command_preview="ipconfig /flushdns",
                reversible=False,
                compatible=True,
                current_value=f"{dns_cache.entry_count} cached entries",
                proposed_value="0 cached entries (cleared)",
            )
        )

    auto_level = tcp_global.autotuning_level.lower()
    if auto_level not in {"normal", "unknown"}:
        score -= 12
        proposals.append(
            OptimizationProposal(
                action_id="set_tcp_autotuning_normal",
                module="network",
                title="Restore TCP Receive Window Auto-Tuning to Normal",
                risk="low",
                explanation=(
                    f"TCP Auto-Tuning is currently '{tcp_global.autotuning_level}', which can throttle "
                    "throughput on modern broadband connections. Restoring 'normal' lets Windows scale buffers safely."
                ),
                command_preview="netsh int tcp set global autotuninglevel=normal",
                reversible=True,
                compatible=True,
                current_value=tcp_global.autotuning_level,
                proposed_value="normal",
                params={"previous_level": tcp_global.autotuning_level},
            )
        )

    if primary_adapter is not None:
        matched_mtu = next(
            (m for m in mtu_interfaces if m.name.lower() == primary_adapter.name.lower()),
            None,
        )
        if matched_mtu is not None and matched_mtu.mtu < 1400:
            score -= 10
            proposals.append(
                OptimizationProposal(
                    action_id="mtu_advisory",
                    module="network",
                    title=f"Low MTU detected on {matched_mtu.name} ({matched_mtu.mtu} bytes)",
                    risk="medium",
                    explanation=(
                        "An MTU below 1400 (outside a VPN tunnel) can fragment packets. Inspect VPN/PPPoE "
                        "settings or test standard 1500 MTU if no tunnel is active."
                    ),
                    command_preview=f'netsh interface ipv4 set subinterface "{matched_mtu.name}" mtu=1500 store=persistent',
                    reversible=True,
                    compatible=not primary_adapter.is_vpn,
                    compatibility_note=(
                        "Skipped automatically because a VPN adapter is active (lower MTU is normal for VPNs)."
                        if primary_adapter.is_vpn
                        else ""
                    ),
                    current_value=str(matched_mtu.mtu),
                    proposed_value="1500",
                    params={"adapter": matched_mtu.name, "previous_mtu": matched_mtu.mtu},
                )
            )

    return max(0, min(100, score)), tuple(proposals)


def scan_network_optimizations() -> NetworkScanSnapshot:
    with ThreadPoolExecutor(max_workers=5) as pool:
        fut_adapters = pool.submit(collect_adapters)
        fut_cache = pool.submit(inspect_dns_cache)
        fut_tcp = pool.submit(inspect_tcp_global)
        fut_mtu = pool.submit(inspect_mtu)
        fut_dns = pool.submit(benchmark_dns)

        adapters = fut_adapters.result()
        dns_cache = fut_cache.result()
        tcp_global = fut_tcp.result()
        mtu_list = fut_mtu.result()
        dns_bench = fut_dns.result()

    up_physical = [a for a in adapters if a.status.lower() == "up" and not a.is_virtual]
    primary = (
        up_physical[0]
        if up_physical
        else next((a for a in adapters if a.status.lower() == "up"), None)
    )
    score, proposals = build_network_proposals(
        primary_adapter=primary,
        dns_cache=dns_cache,
        tcp_global=tcp_global,
        mtu_interfaces=mtu_list,
        dns_benchmarks=dns_bench,
    )
    return NetworkScanSnapshot(
        primary_adapter=primary,
        dns_cache=dns_cache,
        tcp_global=tcp_global,
        mtu_interfaces=mtu_list,
        dns_benchmarks=dns_bench,
        network_score=score,
        proposals=proposals,
    )


def _run_cmd(args: list[str]) -> tuple[bool, str]:
    res = subprocess.run(
        args,
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=12,
        creationflags=CREATE_NO_WINDOW,
    )
    output = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    return res.returncode == 0, output


def apply_dns_provider(
    adapter_name: str,
    provider_key: str,
    previous_dns: tuple[str, ...] | list[str],
    history_store: OptimizerHistoryStore,
    *,
    dry_run: bool = False,
) -> ApplyOutcome:
    if provider_key not in DNS_PROVIDERS:
        return ApplyOutcome(False, dry_run, f"Unknown DNS provider: {provider_key}")
    label, ips = DNS_PROVIDERS[provider_key]
    if dry_run:
        return ApplyOutcome(
            True,
            True,
            f"[Dry-Run] Would set {adapter_name} DNS to {label} (previous: {', '.join(previous_dns) or 'DHCP'}).",
        )

    if not ips:
        ok, out = _run_cmd(
            ["netsh", "interface", "ip", "set", "dns", f"name={adapter_name}", "source=dhcp"]
        )
    else:
        ok, out = _run_cmd(
            [
                "netsh",
                "interface",
                "ip",
                "set",
                "dns",
                f"name={adapter_name}",
                "static",
                ips[0],
                "primary",
            ]
        )
        if ok and len(ips) > 1:
            _run_cmd(
                [
                    "netsh",
                    "interface",
                    "ip",
                    "add",
                    "dns",
                    f"name={adapter_name}",
                    ips[1],
                    "index=2",
                ]
            )

    if not ok:
        return ApplyOutcome(
            False,
            False,
            f"Failed to update DNS (may require running OpenTrace as Administrator): {out}",
        )

    record = history_store.record_change(
        module="network",
        action_id="switch_dns",
        title=f"Set {adapter_name} DNS to {label}",
        risk="low",
        explanation="Updated adapter IPv4 DNS servers with snapshot of previous configuration.",
        before_state={"adapter": adapter_name, "previous_dns": list(previous_dns)},
        after_state={"adapter": adapter_name, "new_dns": list(ips)},
        before_metric=", ".join(previous_dns) or "DHCP",
        after_metric=", ".join(ips) or "DHCP",
        reversible=True,
    )
    return ApplyOutcome(True, False, f"Applied {label} DNS to {adapter_name}.", record=record)


def apply_network_proposal(
    proposal: OptimizationProposal,
    history_store: OptimizerHistoryStore,
    *,
    dry_run: bool = False,
) -> ApplyOutcome:
    if not proposal.compatible:
        return ApplyOutcome(
            False,
            dry_run,
            proposal.compatibility_note or "Incompatible with current configuration.",
        )

    if dry_run:
        return ApplyOutcome(
            True,
            True,
            f"[Dry-Run] {proposal.title}\nCommand: {proposal.command_preview}\n"
            f"Change: {proposal.current_value} -> {proposal.proposed_value}",
        )

    if proposal.action_id == "flush_dns_cache":
        ok, out = _run_cmd(["ipconfig", "/flushdns"])
        if not ok:
            return ApplyOutcome(False, False, f"Flush DNS failed: {out}")
        rec = history_store.record_change(
            module="network",
            action_id="flush_dns_cache",
            title=proposal.title,
            risk=proposal.risk,
            explanation=proposal.explanation,
            before_state={"cached": proposal.current_value},
            after_state={"cached": "flushed"},
            before_metric=proposal.current_value,
            after_metric="Flushed",
            reversible=False,
        )
        return ApplyOutcome(True, False, "Windows DNS resolver cache flushed.", record=rec)

    if proposal.action_id == "switch_dns_cloudflare":
        return apply_dns_provider(
            str(proposal.params.get("adapter") or ""),
            "cloudflare",
            proposal.params.get("previous_dns") or [],
            history_store,
            dry_run=False,
        )

    if proposal.action_id == "set_tcp_autotuning_normal":
        ok, out = _run_cmd(["netsh", "int", "tcp", "set", "global", "autotuninglevel=normal"])
        if not ok:
            return ApplyOutcome(
                False, False, f"Could not update TCP Auto-Tuning (admin required): {out}"
            )
        prev = str(proposal.params.get("previous_level") or "disabled")
        rec = history_store.record_change(
            module="network",
            action_id="set_tcp_autotuning_normal",
            title=proposal.title,
            risk=proposal.risk,
            explanation=proposal.explanation,
            before_state={"autotuning_level": prev},
            after_state={"autotuning_level": "normal"},
            before_metric=prev,
            after_metric="normal",
            reversible=True,
        )
        return ApplyOutcome(True, False, "TCP Auto-Tuning restored to normal.", record=rec)

    return ApplyOutcome(False, False, f"Advisory item only: {proposal.command_preview}")


def rollback_network_record(
    record: OptimizationRecord,
    history_store: OptimizerHistoryStore,
) -> ApplyOutcome:
    if not record.reversible or record.rolled_back:
        return ApplyOutcome(
            False, False, "This change is not reversible or was already rolled back."
        )

    if record.action_id == "switch_dns":
        adapter = str(record.before_state.get("adapter") or "")
        prev_dns = list(record.before_state.get("previous_dns") or [])
        if not adapter:
            return ApplyOutcome(False, False, "Missing adapter name in rollback snapshot.")
        if not prev_dns:
            ok, out = _run_cmd(
                ["netsh", "interface", "ip", "set", "dns", f"name={adapter}", "source=dhcp"]
            )
        else:
            ok, out = _run_cmd(
                [
                    "netsh",
                    "interface",
                    "ip",
                    "set",
                    "dns",
                    f"name={adapter}",
                    "static",
                    prev_dns[0],
                    "primary",
                ]
            )
            if ok and len(prev_dns) > 1:
                _run_cmd(
                    [
                        "netsh",
                        "interface",
                        "ip",
                        "add",
                        "dns",
                        f"name={adapter}",
                        prev_dns[1],
                        "index=2",
                    ]
                )
        if not ok:
            return ApplyOutcome(False, False, f"Rollback failed (admin may be required): {out}")
        updated = history_store.mark_rolled_back(record.id)
        return ApplyOutcome(True, False, f"Restored previous DNS on {adapter}.", record=updated)

    if record.action_id == "set_tcp_autotuning_normal":
        prev_level = str(record.before_state.get("autotuning_level") or "normal")
        ok, out = _run_cmd(
            ["netsh", "int", "tcp", "set", "global", f"autotuninglevel={prev_level}"]
        )
        if not ok:
            return ApplyOutcome(False, False, f"Rollback failed: {out}")
        updated = history_store.mark_rolled_back(record.id)
        return ApplyOutcome(
            True, False, f"Restored TCP Auto-Tuning to {prev_level}.", record=updated
        )

    return ApplyOutcome(False, False, f"No automatic rollback handler for {record.action_id}.")
