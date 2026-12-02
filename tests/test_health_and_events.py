"""Tests for system health collectors, Event Viewer parsing, smart log analyzer, and PE DLL inspector."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from opentrace.events import (
    analyze_log_text,
    format_log_summary_markdown,
    inspect_pe_imports,
    parse_events_payload,
)
from opentrace.health import (
    parse_battery_payload,
    parse_disks_payload,
    parse_services_payload,
    parse_usb_payload,
)
from opentrace.verify import verification_action_for


class HealthTests(unittest.TestCase):
    def test_parse_disks_flags_unhealthy_and_warm_drives(self) -> None:
        payload = [
            {
                "FriendlyName": "Samsung SSD 990 PRO 2TB",
                "MediaType": "SSD",
                "BusType": "NVMe",
                "Size": 2000 * 1024**3,
                "HealthStatus": "Healthy",
                "OperationalStatus": "OK",
                "Temperature": 42,
                "Wear": 4,
                "PowerOnHours": 310,
                "ReadErrorsUncorrected": 0,
                "WriteErrorsUncorrected": 0,
            },
            {
                "FriendlyName": "Old HDD",
                "MediaType": "HDD",
                "BusType": "SATA",
                "Size": 1000 * 1024**3,
                "HealthStatus": "Warning",
                "OperationalStatus": "Predictive Failure",
                "Temperature": 61,
                "ReadErrorsUncorrected": 3,
            },
        ]
        disks = parse_disks_payload(payload)
        self.assertEqual(len(disks), 2)
        self.assertEqual(disks[0].status, "live")
        self.assertEqual(disks[1].status, "critical")
        self.assertIn("read error", disks[1].note.lower())

    def test_parse_battery_calculates_health_and_wear(self) -> None:
        absent = parse_battery_payload({"Present": False})
        self.assertFalse(absent.present)

        bat = parse_battery_payload(
            {
                "Present": True,
                "Name": "Primary Battery",
                "EstimatedChargeRemaining": 88,
                "StatusText": "AC Connected",
                "DesignCapacity": 50000,
                "FullChargedCapacity": 40000,
                "CycleCount": 142,
            }
        )
        self.assertTrue(bat.present)
        self.assertEqual(bat.health_percent, 80.0)
        self.assertEqual(bat.wear_percent, 20.0)
        self.assertEqual(bat.status, "live")

    def test_parse_services_flags_stopped_auto_services(self) -> None:
        payload = [
            {
                "Name": "EventLog",
                "DisplayName": "Windows Event Log",
                "State": "Running",
                "StartMode": "Auto",
                "DelayedAutoStart": False,
            },
            {
                "Name": "Dhcp",
                "DisplayName": "DHCP Client",
                "State": "Stopped",
                "StartMode": "Auto",
                "DelayedAutoStart": False,
            },
        ]
        services = parse_services_payload(payload)
        self.assertEqual(services[0].name, "Dhcp")
        self.assertTrue(services[0].flagged)
        self.assertFalse(services[1].flagged)

    def test_parse_usb_sorts_errors_first(self) -> None:
        payload = [
            {"Name": "USB Mouse", "DeviceID": "USB\\1", "ConfigManagerErrorCode": 0},
            {"Name": "Broken Hub", "DeviceID": "USB\\2", "ConfigManagerErrorCode": 43},
        ]
        devices = parse_usb_payload(payload)
        self.assertEqual(devices[0].name, "Broken Hub")
        self.assertEqual(devices[0].error_code, 43)


class EventsAndLogTests(unittest.TestCase):
    def test_parse_events_payload(self) -> None:
        events = parse_events_payload(
            [
                {
                    "TimeCreated": "2026-12-02T10:15:30.000Z",
                    "LogName": "System",
                    "Level": 1,
                    "Id": 41,
                    "ProviderName": "Microsoft-Windows-Kernel-Power",
                    "Message": "The system has rebooted without cleanly shutting down first.",
                }
            ]
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].level, "Critical")
        self.assertEqual(events[0].event_id, 41)

    def test_smart_log_analyzer_groups_repeated_errors(self) -> None:
        log = (
            "2026-12-02 10:00:01 INFO Starting app\n"
            "2026-12-02 10:00:02 ERROR Failed with code 0xc0000005 in module 1001\n"
            "2026-12-02 10:00:05 ERROR Failed with code 0xc0000005 in module 1002\n"
            "2026-12-02 10:00:09 ERROR DNS_PROBE_FINISHED_NXDOMAIN\n"
        )
        summary = analyze_log_text(log, source_name="app.log")
        self.assertEqual(summary.total_lines, 4)
        self.assertEqual(summary.error_lines, 3)
        self.assertEqual(summary.groups[0].count, 2)
        self.assertEqual(summary.groups[0].matched_id, "access_violation")
        md = format_log_summary_markdown(summary)
        self.assertIn("app.log", md)
        self.assertIn("0xc0000005", md)

    def test_pe_inspector_parses_python_executable(self) -> None:
        report = inspect_pe_imports(Path(sys.executable))
        self.assertEqual(report.error, "")
        self.assertIn("64", report.architecture)
        self.assertTrue(any(d.lower().startswith("kernel32") for d in report.imported_dlls))

    def test_verification_mapping(self) -> None:
        self.assertIsNotNone(verification_action_for("dns_resolution"))
        self.assertIsNone(verification_action_for("unknown_id"))


if __name__ == "__main__":
    unittest.main()
