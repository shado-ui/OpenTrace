"""One-click self-contained HTML diagnostic report builder."""

from __future__ import annotations

import html
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

from . import __version__
from .drivers import DriverReport, collect_drivers
from .events import WindowsEvent, collect_recent_events
from .hardware import StaticSystemInfo, collect_static_info, format_bytes
from .health import SystemHealthReport, collect_system_health
from .network import NetworkReport, run_network_diagnostics
from .plugins import PluginCheckResult, run_all_plugins


@dataclass(frozen=True)
class DiagnosticBundle:
    system: StaticSystemInfo
    health: SystemHealthReport
    drivers: DriverReport
    network: NetworkReport | None = None
    events: tuple[WindowsEvent, ...] = field(default_factory=tuple)
    plugins: tuple[PluginCheckResult, ...] = field(default_factory=tuple)
    redact_hostname: bool = True
    generated_at: datetime = field(default_factory=datetime.now)


def collect_diagnostic_bundle(
    *,
    include_network: bool = True,
    redact_hostname: bool = True,
) -> DiagnosticBundle:
    """Collect a comprehensive local snapshot across all OpenTrace modules concurrently."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        fut_sys = pool.submit(collect_static_info)
        fut_health = pool.submit(collect_system_health)
        fut_drivers = pool.submit(collect_drivers)
        fut_events = pool.submit(collect_recent_events, 20)
        fut_plugins = pool.submit(run_all_plugins)
        fut_net = pool.submit(run_network_diagnostics) if include_network else None

        system = fut_sys.result()
        health = fut_health.result()
        drivers = fut_drivers.result()
        events = fut_events.result()
        plugins = fut_plugins.result()
        network = fut_net.result() if fut_net is not None else None

    return DiagnosticBundle(
        system=system,
        health=health,
        drivers=drivers,
        network=network,
        events=events,
        plugins=plugins,
        redact_hostname=redact_hostname,
    )


def _esc(text: object) -> str:
    return html.escape(str(text or ""))


def _badge(status: str, text: str | None = None) -> str:
    cls = {
        "live": "ok",
        "ok": "ok",
        "resolved": "ok",
        "warning": "warn",
        "critical": "crit",
        "info": "info",
    }.get(status.lower(), "info")
    return f'<span class="badge {cls}">{_esc(text or status.upper())}</span>'


def render_html_report(bundle: DiagnosticBundle) -> str:
    """Render a self-contained, shareable HTML5 diagnostic report."""
    sys_info = bundle.system
    hostname = "<redacted>" if bundle.redact_hostname else sys_info.hostname
    flagged_drivers = [d for d in bundle.drivers.drivers if d.status != "ok"]

    disk_rows = (
        "".join(
            f"<tr><td>{_esc(d.name)}</td><td>{_esc(d.media_type)} / {_esc(d.bus_type)}</td>"
            f"<td>{format_bytes(d.size_bytes)}</td>"
            f"<td>{f'{d.temperature_c} °C' if d.temperature_c is not None else '—'}</td>"
            f"<td>{f'{d.wear_percent}%' if d.wear_percent is not None else '—'}</td>"
            f"<td>{_badge(d.status, d.health_status)}</td></tr>"
            for d in bundle.health.disks
        )
        or "<tr><td colspan='6'>No physical disk counters reported.</td></tr>"
    )

    gpu_rows = (
        "".join(
            f"<tr><td>{_esc(g.name)}</td><td>{_esc(g.driver_version)}</td>"
            f"<td>{_esc(g.driver_date)}</td>"
            f"<td>{f'{g.vram_gb:.1f} GB' if g.vram_gb else 'Shared / Unknown'}</td>"
            f"<td>{_badge('ok' if g.status.lower() in {'ok', ''} else 'warning', g.status or 'OK')}</td></tr>"
            for g in sys_info.gpus
        )
        or "<tr><td colspan='5'>No display adapters reported.</td></tr>"
    )

    driver_rows = (
        "".join(
            f"<tr><td>{_badge(d.status)}</td><td>{_esc(d.category)}</td><td>{_esc(d.name)}</td>"
            f"<td>{_esc(d.version)}</td><td>{_esc(d.driver_date)}</td><td>{_esc(d.flag_reason)}</td></tr>"
            for d in flagged_drivers[:30]
        )
        or "<tr><td colspan='6'>All scanned drivers look healthy.</td></tr>"
    )

    event_rows = (
        "".join(
            f"<tr><td>{_esc(e.timestamp)}</td><td>{_badge('critical' if e.level == 'Critical' else 'warning', e.level)}</td>"
            f"<td>{_esc(e.log_name)} #{e.event_id}</td><td>{_esc(e.source)}</td><td>{_esc(e.message[:220])}</td></tr>"
            for e in bundle.events[:20]
        )
        or "<tr><td colspan='5'>No recent Critical or Error events found.</td></tr>"
    )

    stopped_svcs = bundle.health.stopped_auto_services
    svc_rows = (
        "".join(
            f"<tr><td>{_esc(s.display_name)}</td><td><code>{_esc(s.name)}</code></td>"
            f"<td>{_esc(s.state)}</td><td>{_esc(s.start_mode)}</td></tr>"
            for s in stopped_svcs[:20]
        )
        or "<tr><td colspan='4'>All core automatic services are running.</td></tr>"
    )

    bat = bundle.health.battery
    battery_html = (
        f"<p><strong>{_esc(bat.name)}</strong> — {bat.charge_percent if bat.charge_percent is not None else '?'}% "
        f"({_esc(bat.status_text)}) · Health: {bat.health_percent if bat.health_percent is not None else '?'}% "
        f"· Cycles: {bat.cycle_count if bat.cycle_count is not None else '—'}</p>"
        if bat.present
        else "<p>No battery detected (desktop PC or AC-only device).</p>"
    )

    if bundle.network is not None:
        net = bundle.network
        ping_list = "".join(
            f"<li><strong>{_esc(p.label)} ({_esc(p.target)})</strong>: "
            f"{p.loss_percent:.0f}% loss, avg {f'{p.avg_ms:.1f} ms' if p.avg_ms is not None else 'n/a'}</li>"
            for p in net.pings
        )
        dns_list = "".join(
            f"<li><strong>{_esc(d.resolver_name)}</strong>: "
            f"{'OK (' + str(d.latency_ms) + ' ms)' if d.success else 'FAILED (' + _esc(d.error) + ')'}</li>"
            for d in net.dns_checks
        )
        network_html = (
            f"<p>{_badge(net.verdict.severity, net.verdict.title)} — {_esc(net.verdict.summary)}</p>"
            f"<ul>{ping_list}{dns_list}</ul>"
        )
    else:
        network_html = "<p>Network test was skipped for offline report generation.</p>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>OpenTrace Diagnostic Report</title>
<style>
  body {{ font-family: "Segoe UI", system-ui, sans-serif; background: #0b0e14; color: #e8eef7; margin: 0; padding: 28px; line-height: 1.5; }}
  .wrap {{ max-width: 1080px; margin: 0 auto; }}
  .header {{ display: flex; justify-content: space-between; align-items: baseline; border-bottom: 1px solid #1c2432; padding-bottom: 14px; margin-bottom: 22px; }}
  h1 {{ margin: 0; font-size: 24px; color: #f4f8ff; }}
  .meta {{ color: #8b97aa; font-size: 13px; }}
  .card {{ background: #11161f; border: 1px solid #1c2432; border-radius: 12px; padding: 18px 20px; margin-bottom: 16px; }}
  h2 {{ margin: 0 0 12px 0; font-size: 14px; text-transform: uppercase; letter-spacing: 0.08em; color: #7e8b9f; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #1a2230; vertical-align: top; }}
  th {{ color: #8b97aa; font-weight: 600; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 8px; font-size: 11px; font-weight: 700; }}
  .ok {{ background: rgba(45,212,191,0.15); color: #2dd4bf; border: 1px solid rgba(45,212,191,0.35); }}
  .warn {{ background: rgba(245,181,68,0.15); color: #f5b544; border: 1px solid rgba(245,181,68,0.35); }}
  .crit {{ background: rgba(248,113,113,0.15); color: #f87171; border: 1px solid rgba(248,113,113,0.35); }}
  .info {{ background: rgba(91,140,255,0.15); color: #7ea6ff; border: 1px solid rgba(91,140,255,0.35); }}
  code {{ font-family: "Cascadia Mono", Consolas, monospace; font-size: 12px; color: #aab6c8; }}
  @media print {{ body {{ background: #ffffff; color: #111827; }} .card {{ background: #ffffff; border-color: #d1d5db; }} }}
</style>
</head>
<body>
<div class="wrap">
  <div class="header">
    <div><h1>OpenTrace Diagnostic Report</h1><div class="meta">Local-first Windows system snapshot · v{__version__}</div></div>
    <div class="meta">Generated {_esc(bundle.generated_at.strftime("%Y-%m-%d %H:%M:%S"))}</div>
  </div>
  <div class="card">
    <h2>System Summary</h2>
    <p><strong>OS:</strong> {_esc(sys_info.os_name)} {_esc(sys_info.os_version)} (build {_esc(sys_info.os_build)}) · {_esc(sys_info.architecture)} · <strong>Device:</strong> {_esc(hostname)}</p>
    <p><strong>CPU:</strong> {_esc(sys_info.cpu_name)} ({sys_info.physical_cores or "?"}C/{sys_info.logical_cores or "?"}T) · <strong>RAM:</strong> {format_bytes(sys_info.ram_total)} · <strong>Startup entries:</strong> {len(bundle.health.startup_items)}</p>
  </div>
  <div class="card"><h2>Graphics Adapters</h2><table><thead><tr><th>Name</th><th>Driver</th><th>Date</th><th>VRAM</th><th>Status</th></tr></thead><tbody>{gpu_rows}</tbody></table></div>
  <div class="card"><h2>Disk SMART &amp; Health</h2><table><thead><tr><th>Drive</th><th>Type</th><th>Size</th><th>Temp</th><th>Wear</th><th>Health</th></tr></thead><tbody>{disk_rows}</tbody></table></div>
  <div class="card"><h2>Battery Health</h2>{battery_html}</div>
  <div class="card"><h2>Network Diagnostics</h2>{network_html}</div>
  <div class="card"><h2>Flagged Drivers ({len(flagged_drivers)} of {bundle.drivers.total_count})</h2><table><thead><tr><th>Status</th><th>Category</th><th>Device</th><th>Version</th><th>Date</th><th>Reason</th></tr></thead><tbody>{driver_rows}</tbody></table></div>
  <div class="card"><h2>Stopped Automatic Services ({len(stopped_svcs)})</h2><table><thead><tr><th>Display Name</th><th>Service</th><th>State</th><th>Start Mode</th></tr></thead><tbody>{svc_rows}</tbody></table></div>
  <div class="card"><h2>Recent Critical / Error Windows Events</h2><table><thead><tr><th>Time</th><th>Level</th><th>Log / ID</th><th>Source</th><th>Message</th></tr></thead><tbody>{event_rows}</tbody></table></div>
</div>
</body>
</html>
"""
