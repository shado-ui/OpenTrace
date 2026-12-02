"""Tests for HTML diagnostic reports, plugin loader, global search, and extended network/driver helpers."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from opentrace.drivers import DriverReport, vendor_support_url
from opentrace.fix_library import FixLibrary
from opentrace.hardware import StaticSystemInfo
from opentrace.health import DiskHealth, SystemHealthReport
from opentrace.network import parse_tracert_output, parse_wifi_output
from opentrace.plugins import discover_plugins, execute_plugin, write_sample_plugin
from opentrace.report import DiagnosticBundle, render_html_report
from opentrace.search import global_search


class ReportPluginSearchTests(unittest.TestCase):
    def test_plugin_discovery_and_execution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plugin_dir = Path(tmp)
            sample_path = write_sample_plugin(plugin_dir)
            self.assertTrue(sample_path.exists())
            plugins = discover_plugins(plugin_dir)
            self.assertEqual(len(plugins), 1)
            result = execute_plugin(plugins[0])
            self.assertEqual(result.plugin_id, "hosts-file-check")
            self.assertIn(result.status, {"live", "warning", "critical", "info"})

    def test_render_html_report_redacts_hostname_and_escapes_html(self) -> None:
        bundle = DiagnosticBundle(
            system=StaticSystemInfo(
                cpu_name="AMD Ryzen 5 <Test>",
                hostname="SECRET-HOST",
                os_name="Windows 11 Pro",
            ),
            health=SystemHealthReport(
                disks=(DiskHealth(name="NVMe Drive", media_type="SSD", health_status="Healthy"),)
            ),
            drivers=DriverReport(),
            redact_hostname=True,
        )
        html_out = render_html_report(bundle)
        self.assertIn("OpenTrace Diagnostic Report", html_out)
        self.assertNotIn("SECRET-HOST", html_out)
        self.assertIn("&lt;redacted&gt;", html_out)
        self.assertIn("AMD Ryzen 5 &lt;Test&gt;", html_out)

    def test_global_search_hits_both_analyzer_and_fix_library(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib = FixLibrary(Path(tmp) / "fixes.db")
            hits = global_search("0xc000007b", library=lib)
            kinds = {hit.kind for hit in hits}
            self.assertEqual(kinds, {"error", "fix"})

    def test_vendor_support_url(self) -> None:
        self.assertIsNotNone(vendor_support_url("NVIDIA", "GeForce RTX 5060 Ti"))
        self.assertIsNotNone(vendor_support_url("Intel Corporation", "Wi-Fi 6E"))
        self.assertIsNone(vendor_support_url("Generic Unknown Co"))

    def test_parse_wifi_and_tracert(self) -> None:
        wifi_raw = """
    Name                   : Wi-Fi
    State                  : connected
    SSID                   : HomeNet
    Radio type             : 802.11ax
    Channel                : 36
    Signal                 : 92%
"""
        wifi = parse_wifi_output(wifi_raw)
        self.assertTrue(wifi.connected)
        self.assertEqual(wifi.ssid, "HomeNet")
        self.assertEqual(wifi.signal_percent, 92)

        tracert_raw = """
  1    <1 ms    <1 ms     1 ms  192.168.1.1
  2     *        *        *     Request timed out.
  3    11 ms    12 ms    11 ms  1.1.1.1
"""
        hops = parse_tracert_output(tracert_raw)
        self.assertEqual(len(hops), 3)
        self.assertEqual(hops[0].address, "192.168.1.1")
        self.assertTrue(hops[1].timed_out)
        self.assertEqual(hops[2].address, "1.1.1.1")


if __name__ == "__main__":
    unittest.main()
