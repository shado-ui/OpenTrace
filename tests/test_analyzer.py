"""Tests for the local error analyzer and formatting helpers."""

from __future__ import annotations

import unittest

from opentrace.analyzer import analyze, extract_codes
from opentrace.hardware import format_bytes, format_uptime


class AnalyzerTests(unittest.TestCase):
    def test_empty_input_returns_none(self) -> None:
        self.assertIsNone(analyze(""))
        self.assertIsNone(analyze("   \n "))

    def test_access_violation(self) -> None:
        result = analyze("The program crashed with 0xc0000005 (access violation).")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.entry.id, "access_violation")
        self.assertEqual(result.confidence, "High")
        self.assertIn("0xc0000005", result.codes)

    def test_irql_stop_code(self) -> None:
        result = analyze("IRQL_NOT_LESS_OR_EQUAL")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.entry.id, "irql_not_less_or_equal")
        self.assertEqual(result.confidence, "Medium")

    def test_invalid_image_format_with_context(self) -> None:
        result = analyze(
            "The application was unable to start correctly (0xc000007b). "
            "It crashes right after launch."
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.entry.id, "invalid_image_format")

    def test_dns_error(self) -> None:
        result = analyze("DNS_PROBE_FINISHED_NXDOMAIN")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.entry.id, "dns_resolution")

    def test_windows_update_code(self) -> None:
        result = analyze("Windows Update failed with error 0x80073712")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.entry.id, "component_store_corrupt")

    def test_unknown_code_falls_back(self) -> None:
        result = analyze("Something broke with 0xdeadbeef")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertIsNone(result.entry)
        self.assertEqual(result.confidence, "Low")
        self.assertEqual(result.codes, ("0xdeadbeef",))

    def test_extract_codes_deduplicates(self) -> None:
        codes = extract_codes("0xC0000005 and 0xc0000005 and 0x80070005")
        self.assertEqual(codes, ("0xc0000005", "0x80070005"))

    def test_plain_text_without_code_still_matches_keyword(self) -> None:
        result = analyze("bootmgr is missing")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.entry.id, "boot_config_error")

    def test_new_entries_match_accurately(self) -> None:
        cases = (
            ("VIDEO_DXGKRNL_FATAL_ERROR 0x00000113", "dxgkrnl_fatal_error"),
            ("Stop code: BAD_SYSTEM_CONFIG_INFO", "bad_system_config_info"),
            ("UNMOUNTABLE_BOOT_VOLUME 0x000000ed", "unmountable_boot_volume"),
            ("CLOCK_WATCHDOG_TIMEOUT", "clock_watchdog_timeout"),
            ("WSL2 failed to start with error 0x80370102", "hyperv_virtualization_error"),
            ("Windows Update error 0x80070422", "windows_update_service_disabled"),
            ("Installation failed with 0x80070643", "msi_install_fatal_error"),
            ("The application failed to initialize (0xc0000135)", "dll_not_found_0xc0000135"),
            ("NET::ERR_CERT_DATE_INVALID", "tls_certificate_error"),
            (
                "USB device not recognized (Device Descriptor Request Failed)",
                "usb_device_descriptor_failed",
            ),
        )
        for text, expected_id in cases:
            with self.subTest(expected_id=expected_id):
                result = analyze(text)
                self.assertIsNotNone(result)
                assert result is not None
                assert result.entry is not None
                self.assertEqual(result.entry.id, expected_id)


class FormattingTests(unittest.TestCase):
    def test_format_bytes(self) -> None:
        self.assertEqual(format_bytes(0), "0 B")
        self.assertEqual(format_bytes(1024), "1.0 KB")
        self.assertEqual(format_bytes(1024**3), "1.0 GB")
        self.assertEqual(format_bytes(16 * 1024**3), "16.0 GB")

    def test_format_uptime(self) -> None:
        self.assertEqual(format_uptime(0), "0m")
        self.assertEqual(format_uptime(90), "1m")
        self.assertEqual(format_uptime(3661), "1h 1m")
        self.assertEqual(format_uptime(90061), "1d 1h 1m")


if __name__ == "__main__":
    unittest.main()
