"""Tests for Optimization History, Ping Optimizer, Network Optimizer, and System Optimizer."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from opentrace.network import AdapterInfo, DnsCheck
from opentrace.network_optimizer import (
    DnsCacheSummary,
    MtuInterface,
    TcpGlobalConfig,
    apply_network_proposal,
    build_network_proposals,
    parse_dns_cache_output,
    parse_mtu_output,
    parse_tcp_global_output,
)
from opentrace.optimizer_history import OptimizerHistoryStore
from opentrace.ping_optimizer import (
    PingSample,
    compare_baseline,
    compute_ping_stats,
)
from opentrace.system_optimizer import (
    PowerPlanInfo,
    StartupImpactItem,
    apply_system_proposal,
    build_system_proposals,
    classify_startup_impact,
    find_duplicate_files,
    find_large_files,
    inspect_temp_files,
    parse_power_plans_output,
)


class OptimizerHistoryTests(unittest.TestCase):
    def test_record_rollback_and_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = OptimizerHistoryStore(Path(tmp) / "history.db")
            rec = store.record_change(
                module="network",
                action_id="switch_dns",
                title="Switch Wi-Fi DNS to Cloudflare",
                risk="low",
                explanation="Use 1.1.1.1",
                before_state={"adapter": "Wi-Fi", "previous_dns": ["192.168.1.1"]},
                after_state={"adapter": "Wi-Fi", "new_dns": ["1.1.1.1"]},
                before_metric="192.168.1.1",
                after_metric="1.1.1.1",
                reversible=True,
            )
            self.assertFalse(rec.rolled_back)
            history = store.list_history()
            self.assertEqual(len(history), 1)

            updated = store.mark_rolled_back(rec.id)
            assert updated is not None
            self.assertTrue(updated.rolled_back)

            prof = store.save_profile(
                name="Gaming Clean", module="network", settings={"dns": "1.1.1.1"}
            )
            self.assertEqual(len(store.list_profiles("network")), 1)
            self.assertTrue(store.delete_profile(prof.id))


class PingOptimizerTests(unittest.TestCase):
    def test_compute_stats_and_baseline_comparison(self) -> None:
        before_samples = [
            PingSample(1, "1.1.1.1", 15.0, False),
            PingSample(2, "1.1.1.1", 45.0, False),
            PingSample(3, "1.1.1.1", None, True),
            PingSample(4, "1.1.1.1", 20.0, False),
        ]
        after_samples = [
            PingSample(1, "1.1.1.1", 12.0, False),
            PingSample(2, "1.1.1.1", 13.0, False),
            PingSample(3, "1.1.1.1", 12.0, False),
            PingSample(4, "1.1.1.1", 13.0, False),
        ]
        before = compute_ping_stats("1.1.1.1", before_samples)
        after = compute_ping_stats("1.1.1.1", after_samples)
        self.assertEqual(before.loss_percent, 25.0)
        self.assertEqual(after.loss_percent, 0.0)
        self.assertGreater(after.stability_score, before.stability_score)

        cmp = compare_baseline(before, after)
        self.assertGreater(cmp.score_delta, 0)
        self.assertIn("improvement", cmp.verdict.lower())


class NetworkOptimizerTests(unittest.TestCase):
    def test_parsers(self) -> None:
        cache = parse_dns_cache_output(
            "    Record Name . . . . . : github.com\n    Record Name . . . . . : example.com\n"
        )
        self.assertEqual(cache.entry_count, 2)

        tcp = parse_tcp_global_output(
            "Receive Window Auto-Tuning Level    : disabled\n"
            "ECN Capability                      : disabled\n"
            "RFC 1323 Timestamps                 : disabled\n"
            "Receive-Side Scaling State          : enabled\n"
        )
        self.assertEqual(tcp.autotuning_level, "disabled")
        self.assertEqual(tcp.rss, "enabled")

        mtu = parse_mtu_output("      1500  1  1  connected  Wi-Fi\n")
        self.assertEqual(mtu[0].mtu, 1500)
        self.assertEqual(mtu[0].name, "Wi-Fi")

    def test_proposals_respect_vpn_compatibility_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = OptimizerHistoryStore(Path(tmp) / "history.db")
            adapter = AdapterInfo(name="wg0", status="Up", is_vpn=True, dns_servers=("10.0.0.1",))
            score, proposals = build_network_proposals(
                primary_adapter=adapter,
                dns_cache=DnsCacheSummary(entry_count=12),
                tcp_global=TcpGlobalConfig(autotuning_level="disabled"),
                mtu_interfaces=(MtuInterface("wg0", 1360, "connected"),),
                dns_benchmarks=(
                    DnsCheck("System DNS", "OS", "example.com", False, error="fail"),
                    DnsCheck(
                        "Cloudflare", "1.1.1.1", "example.com", True, ("93.184.216.34",), 12.0
                    ),
                ),
            )
            self.assertLess(score, 100)
            mtu_prop = next(p for p in proposals if p.action_id == "mtu_advisory")
            self.assertFalse(mtu_prop.compatible)

            dns_prop = next(p for p in proposals if p.action_id == "switch_dns_cloudflare")
            dry = apply_network_proposal(dns_prop, store, dry_run=True)
            self.assertTrue(dry.success)
            self.assertTrue(dry.dry_run)
            self.assertEqual(len(store.list_history()), 0)


class SystemOptimizerTests(unittest.TestCase):
    def test_temp_scan_cleanup_and_duplicate_finder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_file = root / "old.tmp"
            new_file = root / "fresh.tmp"
            old_file.write_bytes(b"a" * 2048)
            new_file.write_bytes(b"b" * 1024)
            old_time = time.time() - 48 * 3600
            os.utime(old_file, (old_time, old_time))

            summary = inspect_temp_files(min_age_hours=24.0, temp_dir=root)
            self.assertEqual(summary.total_files, 2)
            self.assertEqual(summary.aged_files, 1)
            self.assertEqual(summary.aged_bytes, 2048)

            store = OptimizerHistoryStore(root / "history.db")
            _, proposals = build_system_proposals(
                ram_percent=55.0,
                system_drive_free_pct=40.0,
                temp_summary=summary,
                startup_items=(
                    StartupImpactItem("Discord", "discord.exe", "HKCU Run", "High", True),
                ),
                power_plans=(
                    PowerPlanInfo("aaa", "Power saver", active=True),
                    PowerPlanInfo("bbb", "Balanced", active=False),
                ),
            )
            temp_prop = next(p for p in proposals if p.action_id == "clean_aged_temp")
            outcome = apply_system_proposal(temp_prop, store, dry_run=False)
            self.assertTrue(outcome.success)
            self.assertFalse(old_file.exists())
            self.assertTrue(new_file.exists())

    def test_startup_impact_power_plans_and_duplicates(self) -> None:
        self.assertEqual(classify_startup_impact("Steam", "steam.exe"), "High")
        plans = parse_power_plans_output(
            "Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced) *"
        )
        self.assertTrue(plans[0].active)

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "a.bin").write_bytes(b"x" * 300_000)
            (d / "b.bin").write_bytes(b"x" * 300_000)
            dups = find_duplicate_files(d, min_kb=100)
            self.assertEqual(len(dups), 1)
            self.assertEqual(len(dups[0].paths), 2)
            large = find_large_files(d, min_mb=1)
            self.assertEqual(len(large), 0)


if __name__ == "__main__":
    unittest.main()
