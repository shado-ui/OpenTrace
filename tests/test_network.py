"""Tests for network diagnostics parsing, DNS decoding, and verdict logic."""

from __future__ import annotations

import struct
import unittest

from opentrace.network import (
    AdapterInfo,
    DnsCheck,
    NetworkReport,
    PingStats,
    diagnose_network,
    format_network_report,
    parse_adapters_payload,
    parse_dns_response,
    parse_ping_output,
    sanitize_hostname,
)


class NetworkTests(unittest.TestCase):
    def test_sanitize_hostname(self) -> None:
        self.assertEqual(sanitize_hostname("https://GitHub.com/shado-ui/OpenTrace"), "GitHub.com")
        self.assertEqual(sanitize_hostname("  example.com:443  "), "example.com")
        self.assertEqual(sanitize_hostname("   "), "example.com")

    def test_parse_ping_output_with_replies(self) -> None:
        sample = """
Pinging 1.1.1.1 with 32 bytes of data:
Reply from 1.1.1.1: bytes=32 time=11ms TTL=58
Reply from 1.1.1.1: bytes=32 time=13ms TTL=58
Reply from 1.1.1.1: bytes=32 time=12ms TTL=58
Reply from 1.1.1.1: bytes=32 time=16ms TTL=58

Ping statistics for 1.1.1.1:
    Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),
Approximate round trip times in milli-seconds:
    Minimum = 11ms, Maximum = 16ms, Average = 13ms
"""
        stats = parse_ping_output("1.1.1.1", "Cloudflare", sample)
        self.assertEqual(stats.sent, 4)
        self.assertEqual(stats.received, 4)
        self.assertEqual(stats.loss_percent, 0.0)
        self.assertEqual(stats.min_ms, 11.0)
        self.assertEqual(stats.max_ms, 16.0)
        self.assertEqual(stats.avg_ms, 13.0)
        self.assertIsNotNone(stats.jitter_ms)

    def test_parse_ping_output_total_loss(self) -> None:
        sample = """
Request timed out.
Request timed out.
Ping statistics for 192.0.2.1:
    Packets: Sent = 2, Received = 0, Lost = 2 (100% loss),
"""
        stats = parse_ping_output("192.0.2.1", "Gateway", sample, sent=2)
        self.assertEqual(stats.received, 0)
        self.assertEqual(stats.loss_percent, 100.0)
        self.assertIn("timed out", stats.error.lower())

    def test_parse_dns_response_decodes_a_record(self) -> None:
        tx_id = 0x1234
        header = struct.pack("!HHHHHH", tx_id, 0x8180, 1, 1, 0, 0)
        qname = b"\x07example\x03com\x00"
        question = qname + struct.pack("!HH", 1, 1)
        answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 300, 4) + bytes([93, 184, 216, 34])
        rcode, ips = parse_dns_response(header + question + answer, tx_id)
        self.assertEqual(rcode, 0)
        self.assertEqual(ips, ("93.184.216.34",))

    def test_parse_adapters_payload_classifies_vpn_and_sorts(self) -> None:
        payload = [
            {
                "Name": "Bluetooth Network Connection",
                "Description": "Bluetooth Device",
                "Status": "Disconnected",
                "LinkSpeed": "3 Mbps",
                "IPv4": [],
                "Gateways": [],
                "DnsServers": [],
            },
            {
                "Name": "wg0",
                "Description": "WireGuard Tunnel",
                "Status": "Up",
                "LinkSpeed": "1 Gbps",
                "IPv4": ["10.66.0.2"],
                "Gateways": [],
                "DnsServers": ["10.66.0.1"],
            },
            {
                "Name": "Wi-Fi",
                "Description": "Intel(R) Wi-Fi 6E AX211",
                "Status": "Up",
                "LinkSpeed": "1.2 Gbps",
                "IPv4": ["192.168.1.50"],
                "Gateways": ["192.168.1.1"],
                "DnsServers": ["192.168.1.1"],
            },
        ]
        adapters = parse_adapters_payload(payload)
        self.assertEqual(adapters[0].name, "Wi-Fi")
        self.assertTrue(any(a.is_vpn for a in adapters))

    def test_verdict_detects_system_dns_failure(self) -> None:
        adapters = (AdapterInfo(name="Wi-Fi", status="Up", gateways=("192.168.1.1",)),)
        pings = (
            PingStats("192.168.1.1", "Gateway", 4, 4, 0.0, 2.0, 3.0, 4.0, 0.7),
            PingStats("1.1.1.1", "Cloudflare", 4, 4, 0.0, 10.0, 12.0, 14.0, 1.4),
        )
        dns = (
            DnsCheck("System DNS", "OS default", "example.com", False, error="timed out"),
            DnsCheck("Cloudflare", "1.1.1.1", "example.com", True, ("93.184.216.34",), 11.0),
        )
        verdict = diagnose_network(adapters, pings, dns, "example.com")
        self.assertEqual(verdict.severity, "warning")
        self.assertIn("System DNS", verdict.title)

    def test_verdict_detects_no_internet_route(self) -> None:
        adapters = (AdapterInfo(name="Ethernet", status="Up", gateways=("192.168.1.1",)),)
        pings = (
            PingStats("192.168.1.1", "Gateway", 4, 4, 0.0, 1.0, 1.0, 2.0, 0.4),
            PingStats("1.1.1.1", "Cloudflare", 4, 0, 100.0, error="Request timed out"),
        )
        verdict = diagnose_network(adapters, pings, (), "example.com")
        self.assertEqual(verdict.severity, "critical")
        self.assertIn("no internet", verdict.title.lower())

    def test_format_network_report_contains_sections(self) -> None:
        report = NetworkReport(
            target_host="example.com",
            adapters=(AdapterInfo(name="Wi-Fi", status="Up", ipv4=("192.168.1.10",)),),
            pings=(PingStats("1.1.1.1", "Cloudflare", 4, 4, 0.0, 10.0, 12.0, 14.0, 1.2),),
            dns_checks=(
                DnsCheck("Cloudflare", "1.1.1.1", "example.com", True, ("93.184.216.34",), 12.0),
            ),
        )
        text = format_network_report(report)
        self.assertIn("Adapters:", text)
        self.assertIn("Cloudflare", text)
        self.assertIn("93.184.216.34", text)


if __name__ == "__main__":
    unittest.main()
