"""Render the app offscreen and save documentation screenshots.

Usage:
    python scripts/capture_screenshots.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

if not os.environ.get("QT_QPA_PLATFORM"):
    os.environ["QT_QPA_PLATFORM"] = "windows" if sys.platform == "win32" else "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QEventLoop, QTimer

from opentrace.app import create_application
from opentrace.drivers import DriverEntry, DriverReport
from opentrace.health import (
    BatteryHealth,
    DiskHealth,
    ServiceEntry,
    StartupItem,
    SystemHealthReport,
    UsbDevice,
)
from opentrace.network import (
    AdapterInfo,
    ConnectionSummary,
    DnsCheck,
    NetworkReport,
    NetworkVerdict,
    PingStats,
    WifiInfo,
)
from opentrace.network_optimizer import (
    DnsCacheSummary,
    MtuInterface,
    NetworkScanSnapshot,
    TcpGlobalConfig,
    build_network_proposals,
)
from opentrace.ping_optimizer import PingSample
from opentrace.plugins import PluginCheckResult
from opentrace.system_optimizer import (
    PowerPlanInfo,
    ProcessResourceInfo,
    StartupImpactItem,
    SystemScanSnapshot,
    TempSummary,
    build_system_proposals,
)
from opentrace.ui.main_window import MainWindow

OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"


def wait(milliseconds: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


def _sample_network_report() -> NetworkReport:
    adapters = (
        AdapterInfo(
            name="Ethernet",
            description="Intel(R) Ethernet Controller I225-V",
            status="Up",
            link_speed="1 Gbps",
            ipv4=("192.168.1.42",),
            gateways=("192.168.1.1",),
            dns_servers=("192.168.1.1",),
        ),
        AdapterInfo(
            name="Wi-Fi",
            description="Intel(R) Wi-Fi 6E AX211 160MHz",
            status="Disconnected",
            link_speed="0 bps",
        ),
    )
    pings = (
        PingStats("192.168.1.1", "Gateway", 4, 4, 0.0, 0.4, 0.7, 1.1, 0.3),
        PingStats("1.1.1.1", "Cloudflare", 4, 4, 0.0, 10.2, 11.4, 13.0, 1.1),
        PingStats("8.8.8.8", "Google", 4, 4, 0.0, 12.1, 13.5, 15.2, 1.2),
    )
    dns_checks = (
        DnsCheck(
            "System DNS",
            "OS default",
            "example.com",
            False,
            error="Timed out contacting router DNS",
        ),
        DnsCheck("Cloudflare", "1.1.1.1", "example.com", True, ("93.184.216.34",), 11.2),
        DnsCheck("Google", "8.8.8.8", "example.com", True, ("93.184.216.34",), 14.0),
        DnsCheck("Quad9", "9.9.9.9", "example.com", True, ("93.184.216.34",), 16.4),
    )
    verdict = NetworkVerdict(
        severity="warning",
        title="System DNS failed while public resolvers worked",
        summary=(
            "Direct queries to 1.1.1.1, 8.8.8.8, 9.9.9.9 resolved example.com, but Windows' "
            "default DNS resolver failed. Your router or ISP DNS is likely stale or failing."
        ),
        next_steps=(
            "Flush the local DNS cache in a terminal: ipconfig /flushdns.",
            "Set your adapter IPv4 DNS to 1.1.1.1 (Cloudflare) or 8.8.8.8 (Google) in Windows Settings.",
            "If a VPN client is active, reconnect it so its virtual DNS interface refreshes.",
        ),
    )
    return NetworkReport(
        target_host="example.com",
        adapters=adapters,
        pings=pings,
        dns_checks=dns_checks,
        verdict=verdict,
        wifi=WifiInfo(connected=False),
        connections=ConnectionSummary(
            established=18,
            listening=12,
            time_wait=3,
            bytes_sent=128 * 1024 * 1024,
            bytes_recv=840 * 1024 * 1024,
        ),
    )


def _sample_health_report() -> tuple[SystemHealthReport, tuple[PluginCheckResult, ...]]:
    report = SystemHealthReport(
        disks=(
            DiskHealth(
                name="Samsung SSD 990 PRO 2TB",
                media_type="SSD",
                bus_type="NVMe",
                size_bytes=2000 * 1024**3,
                health_status="Healthy",
                operational_status="OK",
                temperature_c=41,
                wear_percent=2,
                power_on_hours=418,
                status="live",
            ),
            DiskHealth(
                name="WD Blue 2TB SATA",
                media_type="HDD",
                bus_type="SATA",
                size_bytes=2000 * 1024**3,
                health_status="Healthy",
                operational_status="OK",
                temperature_c=35,
                power_on_hours=3120,
                status="live",
            ),
        ),
        battery=BatteryHealth(present=False),
        startup_items=(
            StartupItem("OpenTrace", r'"D:\Apps\OpenTrace.exe" --tray', "HKCU Run"),
            StartupItem(
                "SecurityHealth", r"%windir%\system32\SecurityHealthSystray.exe", "HKLM Run"
            ),
        ),
        services=(
            ServiceEntry("Dhcp", "DHCP Client", "Running", "Auto", flagged=False),
            ServiceEntry("Dnscache", "DNS Client", "Running", "Auto", flagged=False),
            ServiceEntry("wuauserv", "Windows Update", "Stopped", "Manual", flagged=False),
        ),
        usb_devices=(
            UsbDevice("USB Root Hub (USB 3.0)", "Microsoft", "OK", 0, "USB\\ROOT_HUB30"),
            UsbDevice("USB Audio Interface", "Focusrite", "OK", 0, "USB\\VID_1235"),
        ),
    )
    plugins = (
        PluginCheckResult(
            plugin_id="hosts-file-check",
            name="Hosts File Sanity Check",
            version="1.0.0",
            status="live",
            summary="0 custom hosts mapping(s) active.",
        ),
    )
    return report, plugins


def _sample_driver_report() -> DriverReport:
    return DriverReport(
        drivers=(
            DriverEntry(
                name="Intel(R) Wi-Fi 6E AX211 160MHz",
                category="Network",
                manufacturer="Intel Corporation",
                provider="Intel",
                version="22.180.0.4",
                driver_date="2023-02-14",
                age_days=1387,
                is_signed=True,
                signer="Microsoft Windows Hardware Compatibility Publisher",
                inf_name="oem18.inf",
                device_id="PCI\\VEN_8086&DEV_51F0",
                status="warning",
                flag_reason="Network driver is 3.8 years old (2023-02-14)",
                recommendation="Check the Intel Corporation support page or Windows Update for a newer network driver.",
            ),
            DriverEntry(
                name="NVIDIA GeForce RTX 4070",
                category="GPU",
                manufacturer="NVIDIA",
                provider="NVIDIA",
                version="32.0.15.6636",
                driver_date="2026-10-12",
                age_days=51,
                is_signed=True,
                signer="Microsoft Windows Hardware Compatibility Publisher",
                inf_name="oem42.inf",
                device_id="PCI\\VEN_10DE&DEV_2786",
                status="ok",
            ),
            DriverEntry(
                name="Samsung NVMe Express Controller",
                category="Storage",
                manufacturer="Samsung Electronics",
                provider="Samsung",
                version="3.3.0.2003",
                driver_date="2026-06-18",
                age_days=167,
                is_signed=True,
                signer="Microsoft Windows Hardware Compatibility Publisher",
                inf_name="oem11.inf",
                device_id="PCI\\VEN_144D&DEV_A80A",
                status="ok",
            ),
            DriverEntry(
                name="Realtek High Definition Audio",
                category="Audio",
                manufacturer="Realtek",
                provider="Realtek Semiconductor Corp.",
                version="6.0.9689.1",
                driver_date="2026-07-09",
                age_days=146,
                is_signed=True,
                signer="Microsoft Windows Hardware Compatibility Publisher",
                inf_name="oem27.inf",
                device_id="HDAUDIO\\FUNC_01&VEN_10EC",
                status="ok",
            ),
            DriverEntry(
                name="AMD PCIe Root Complex",
                category="USB & Chipset",
                manufacturer="AMD",
                provider="AMD",
                version="1.0.0.91",
                driver_date="2026-08-22",
                age_days=102,
                is_signed=True,
                signer="Microsoft Windows Hardware Compatibility Publisher",
                inf_name="oem05.inf",
                device_id="PCI\\VEN_1022&DEV_14D8",
                status="ok",
            ),
        )
    )


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp_data:
        os.environ.setdefault("OPENTRACE_DATA_DIR", tmp_data)
        app = create_application(["opentrace-screenshots"])
        window = MainWindow()
        window.resize(1240, 840)
        window.show()

        ready = QEventLoop()
        window.static_ready.connect(ready.quit)
        QTimer.singleShot(15000, ready.quit)
        ready.exec()
        wait(1400)
        window._overview._set_system_value("Device", "STUDIO-PC")

        overview = window.grab()
        overview.save(str(OUTPUT / "overview.png"))
        print(f"saved {OUTPUT / 'overview.png'} ({overview.width()}x{overview.height()})")

        window.resize(1240, 960)
        window.select_page("health", auto_scan=False)
        health_report, health_plugins = _sample_health_report()
        window._health.apply_report(health_report, health_plugins)
        wait(400)
        health = window.grab()
        health.save(str(OUTPUT / "health.png"))
        print(f"saved {OUTPUT / 'health.png'} ({health.width()}x{health.height()})")

        window.resize(1240, 1030)
        wait(400)
        window.analyze_error(
            "The application was unable to start correctly (0xc000007b). It crashes right after launch."
        )
        wait(500)
        analyzer = window.grab()
        analyzer.save(str(OUTPUT / "analyzer.png"))
        print(f"saved {OUTPUT / 'analyzer.png'} ({analyzer.width()}x{analyzer.height()})")

        window.resize(1240, 1040)
        window.select_page("network", auto_scan=False)
        window._network.apply_report(_sample_network_report())
        wait(400)
        network = window.grab()
        network.save(str(OUTPUT / "network.png"))
        print(f"saved {OUTPUT / 'network.png'} ({network.width()}x{network.height()})")

        window.resize(1240, 860)
        window.select_page("drivers", auto_scan=False)
        window._drivers.apply_report(_sample_driver_report())
        wait(400)
        drivers = window.grab()
        drivers.save(str(OUTPUT / "drivers.png"))
        print(f"saved {OUTPUT / 'drivers.png'} ({drivers.width()}x{drivers.height()})")

        window.resize(1240, 860)
        window.select_page("fixes", auto_scan=False)
        wait(400)
        fixes = window.grab()
        fixes.save(str(OUTPUT / "fixes.png"))
        print(f"saved {OUTPUT / 'fixes.png'} ({fixes.width()}x{fixes.height()})")

        adapter = AdapterInfo(
            name="Ethernet",
            status="Up",
            gateways=("192.168.1.1",),
            dns_servers=("192.168.1.1",),
        )
        dns_bench = (
            DnsCheck("System DNS", "OS default", "example.com", True, ("93.184.216.34",), 34.0),
            DnsCheck(
                "Cloudflare (1.1.1.1)", "1.1.1.1", "example.com", True, ("93.184.216.34",), 11.2
            ),
            DnsCheck("Google (8.8.8.8)", "8.8.8.8", "example.com", True, ("93.184.216.34",), 13.8),
            DnsCheck("Quad9 (9.9.9.9)", "9.9.9.9", "example.com", True, ("93.184.216.34",), 16.5),
        )
        net_score, net_props = build_network_proposals(
            primary_adapter=adapter,
            dns_cache=DnsCacheSummary(entry_count=18),
            tcp_global=TcpGlobalConfig("normal", "disabled", "disabled", "enabled"),
            mtu_interfaces=(MtuInterface("Ethernet", 1500, "connected"),),
            dns_benchmarks=dns_bench,
        )
        net_snap = NetworkScanSnapshot(
            primary_adapter=adapter,
            dns_cache=DnsCacheSummary(entry_count=18),
            tcp_global=TcpGlobalConfig("normal", "disabled", "disabled", "enabled"),
            mtu_interfaces=(MtuInterface("Ethernet", 1500, "connected"),),
            dns_benchmarks=dns_bench,
            network_score=net_score,
            proposals=net_props,
        )
        temp_sum = TempSummary(
            r"D:\dev\.tmp", total_files=42, aged_files=14, aged_bytes=184 * 1024 * 1024
        )
        startup_items = (
            StartupImpactItem("Discord", "Discord.exe", "HKCU Run", "High", True),
            StartupImpactItem(
                "SecurityHealth", "SecurityHealthSystray.exe", "HKLM Run", "Low", True
            ),
        )
        plans = (
            PowerPlanInfo("381b4222", "Balanced", active=True),
            PowerPlanInfo("8c5e7fda", "High performance", active=False),
        )
        sys_score, sys_props = build_system_proposals(
            ram_percent=62.0,
            system_drive_free_pct=34.0,
            temp_summary=temp_sum,
            startup_items=startup_items,
            power_plans=plans,
        )
        sys_snap = SystemScanSnapshot(
            health_score=sys_score,
            ram_percent=62.0,
            ram_available_bytes=6 * 1024**3,
            system_drive_free_pct=34.0,
            temp_summary=temp_sum,
            startup_items=startup_items,
            power_plans=plans,
            top_processes=(ProcessResourceInfo(4120, "python.exe", 185.0, 2.1),),
            proposals=sys_props,
        )

        window.resize(1240, 1020)
        window.select_page("opt_center", auto_scan=False)
        window._opt_center.apply_snapshots(net_snap, sys_snap)
        wait(400)
        opt_center = window.grab()
        opt_center.save(str(OUTPUT / "opt_center.png"))
        print(f"saved {OUTPUT / 'opt_center.png'} ({opt_center.width()}x{opt_center.height()})")

        window.resize(1240, 980)
        window.select_page("ping_opt", auto_scan=False)
        ping_samples = [
            PingSample(i + 1, "1.1.1.1", rtt, False)
            for i, rtt in enumerate(
                [
                    11.4,
                    12.1,
                    11.8,
                    13.0,
                    12.2,
                    11.6,
                    14.1,
                    12.4,
                    11.9,
                    12.0,
                    11.5,
                    12.6,
                    11.8,
                    12.1,
                    11.7,
                ]
            )
        ]
        window._ping_opt.apply_samples("1.1.1.1", ping_samples)
        wait(400)
        ping_opt = window.grab()
        ping_opt.save(str(OUTPUT / "ping_opt.png"))
        print(f"saved {OUTPUT / 'ping_opt.png'} ({ping_opt.width()}x{ping_opt.height()})")

        window.close()
        app.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
