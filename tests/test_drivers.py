"""Tests for driver categorization, Device Manager error flags, and age checks."""

from __future__ import annotations

import unittest
from datetime import date

from opentrace.drivers import (
    DriverReport,
    categorize_driver,
    evaluate_driver,
    format_drivers_report,
    parse_cim_date,
    parse_drivers_payload,
)


class DriverTests(unittest.TestCase):
    def test_parse_cim_date_formats(self) -> None:
        self.assertEqual(parse_cim_date("2025-11-04T00:00:00"), "2025-11-04")
        self.assertEqual(parse_cim_date("20240519000000.000000-000"), "2024-05-19")
        self.assertEqual(parse_cim_date(""), "Unknown")

    def test_categorize_driver(self) -> None:
        self.assertEqual(categorize_driver("Display", "NVIDIA GeForce RTX 4070"), "GPU")
        self.assertEqual(categorize_driver("Net", "Intel(R) Wi-Fi 6E"), "Network")
        self.assertEqual(categorize_driver("SCSIAdapter", "Samsung NVMe Controller"), "Storage")
        self.assertEqual(categorize_driver("MEDIA", "Realtek High Definition Audio"), "Audio")

    def test_microsoft_inbox_2006_date_is_not_flagged(self) -> None:
        status, reason, _, _ = evaluate_driver(
            name="ACPI x64-based PC",
            category="USB & Chipset",
            manufacturer="(Standard computers)",
            provider="Microsoft",
            driver_date="2006-06-21",
            is_signed=True,
            error_code=0,
            today=date(2026, 12, 2),
        )
        self.assertEqual(status, "ok")
        self.assertEqual(reason, "")

    def test_device_manager_error_is_critical(self) -> None:
        status, reason, rec, _ = evaluate_driver(
            name="NVIDIA GeForce RTX 4070",
            category="GPU",
            manufacturer="NVIDIA",
            provider="NVIDIA",
            driver_date="2026-08-01",
            is_signed=True,
            error_code=43,
            today=date(2026, 12, 2),
        )
        self.assertEqual(status, "critical")
        self.assertIn("Code 43", reason)
        self.assertIn("DDU", rec)

    def test_old_gpu_driver_is_warning(self) -> None:
        status, reason, _, age_days = evaluate_driver(
            name="AMD Radeon RX 6700 XT",
            category="GPU",
            manufacturer="Advanced Micro Devices, Inc.",
            provider="Advanced Micro Devices, Inc.",
            driver_date="2023-01-10",
            is_signed=True,
            error_code=0,
            today=date(2026, 12, 2),
        )
        self.assertEqual(status, "warning")
        self.assertIn("years old", reason)
        self.assertIsNotNone(age_days)

    def test_parse_drivers_payload_sorts_errors_first_and_deduplicates(self) -> None:
        payload = {
            "Drivers": [
                {
                    "DeviceName": "Realtek PCIe GbE",
                    "DeviceClass": "Net",
                    "Manufacturer": "Realtek",
                    "DriverVersion": "10.68.815.2023",
                    "DriverDate": "2023-08-15",
                    "IsSigned": True,
                    "DeviceID": "PCI\\VEN_10EC&DEV_8168",
                },
                {
                    "DeviceName": "Realtek PCIe GbE",
                    "DeviceClass": "Net",
                    "Manufacturer": "Realtek",
                    "DriverVersion": "10.68.815.2023",
                    "DriverDate": "2023-08-15",
                    "IsSigned": True,
                    "DeviceID": "PCI\\VEN_10EC&DEV_8168",
                },
                {
                    "DeviceName": "Intel Wi-Fi",
                    "DeviceClass": "Net",
                    "Manufacturer": "Intel",
                    "DriverVersion": "23.10.0.8",
                    "DriverDate": "2026-09-01",
                    "IsSigned": True,
                    "DeviceID": "PCI\\VEN_8086&DEV_2725",
                },
            ],
            "Errors": [
                {"DeviceID": "PCI\\VEN_8086&DEV_2725", "ConfigManagerErrorCode": 10},
            ],
        }
        entries = parse_drivers_payload(payload, today=date(2026, 12, 2))
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].name, "Intel Wi-Fi")
        self.assertEqual(entries[0].status, "critical")

        markdown = format_drivers_report(DriverReport(drivers=entries))
        self.assertIn("OpenTrace Driver Report", markdown)
        self.assertIn("Intel Wi-Fi", markdown)


if __name__ == "__main__":
    unittest.main()
