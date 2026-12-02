"""Dedicated Ping Optimizer: continuous sampling, jitter, stability score, and baseline deltas."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime

from .hardware import CREATE_NO_WINDOW
from .network import run_ping, sanitize_hostname


@dataclass(frozen=True)
class PingSample:
    seq: int
    target: str
    rtt_ms: float | None
    timed_out: bool
    timestamp: str = ""


@dataclass(frozen=True)
class PingSessionStats:
    target: str
    sent: int
    received: int
    loss_percent: float
    min_ms: float | None
    avg_ms: float | None
    max_ms: float | None
    jitter_ms: float | None
    stability_score: int
    grade: str


@dataclass(frozen=True)
class TargetComparisonRow:
    target: str
    label: str
    stats: PingSessionStats


@dataclass(frozen=True)
class BaselineComparison:
    before: PingSessionStats
    after: PingSessionStats
    avg_delta_ms: float | None
    jitter_delta_ms: float | None
    loss_delta_pct: float
    score_delta: int
    verdict: str


def calculate_stability_score(
    *,
    loss_percent: float,
    jitter_ms: float | None,
    avg_ms: float | None,
) -> tuple[int, str]:
    """Compute a 0-100 stability score prioritizing packet loss and jitter over raw distance."""
    score = 100.0
    score -= min(60.0, max(0.0, loss_percent) * 2.5)
    if jitter_ms is not None:
        score -= min(28.0, max(0.0, jitter_ms) * 1.25)
    if avg_ms is not None and avg_ms > 50.0:
        score -= min(18.0, (avg_ms - 50.0) * 0.12)

    final = max(0, min(100, round(score)))
    if final >= 85:
        grade = "Excellent"
    elif final >= 70:
        grade = "Good"
    elif final >= 50:
        grade = "Fair"
    else:
        grade = "Poor"
    return final, grade


def compute_ping_stats(target: str, samples: Sequence[PingSample]) -> PingSessionStats:
    """Summarize a sequence of PingSample measurements into min/avg/max, RFC-style jitter, and score."""
    sent = len(samples)
    if sent == 0:
        return PingSessionStats(
            target=target,
            sent=0,
            received=0,
            loss_percent=0.0,
            min_ms=None,
            avg_ms=None,
            max_ms=None,
            jitter_ms=None,
            stability_score=0,
            grade="No data",
        )

    rtts = [s.rtt_ms for s in samples if not s.timed_out and s.rtt_ms is not None]
    received = len(rtts)
    loss_percent = round(((sent - received) / sent) * 100.0, 1)

    if not rtts:
        score, grade = calculate_stability_score(
            loss_percent=loss_percent, jitter_ms=None, avg_ms=None
        )
        return PingSessionStats(
            target=target,
            sent=sent,
            received=0,
            loss_percent=loss_percent,
            min_ms=None,
            avg_ms=None,
            max_ms=None,
            jitter_ms=None,
            stability_score=score,
            grade=grade,
        )

    min_ms = round(min(rtts), 1)
    max_ms = round(max(rtts), 1)
    avg_ms = round(sum(rtts) / len(rtts), 1)
    if len(rtts) > 1:
        diffs = [abs(rtts[i] - rtts[i - 1]) for i in range(1, len(rtts))]
        jitter_ms = round(sum(diffs) / len(diffs), 1)
    else:
        jitter_ms = 0.0

    score, grade = calculate_stability_score(
        loss_percent=loss_percent,
        jitter_ms=jitter_ms,
        avg_ms=avg_ms,
    )
    return PingSessionStats(
        target=target,
        sent=sent,
        received=received,
        loss_percent=loss_percent,
        min_ms=min_ms,
        avg_ms=avg_ms,
        max_ms=max_ms,
        jitter_ms=jitter_ms,
        stability_score=score,
        grade=grade,
    )


def compare_baseline(before: PingSessionStats, after: PingSessionStats) -> BaselineComparison:
    """Compare before/after PingSessionStats honestly without manufacturing improvements."""
    avg_delta = (
        round(after.avg_ms - before.avg_ms, 1)
        if before.avg_ms is not None and after.avg_ms is not None
        else None
    )
    jitter_delta = (
        round(after.jitter_ms - before.jitter_ms, 1)
        if before.jitter_ms is not None and after.jitter_ms is not None
        else None
    )
    loss_delta = round(after.loss_percent - before.loss_percent, 1)
    score_delta = after.stability_score - before.stability_score

    if score_delta >= 5 or loss_delta <= -2.0:
        verdict = f"Measurable improvement: stability +{score_delta} pts (loss {loss_delta:+.1f}%)."
    elif score_delta <= -5 or loss_delta >= 2.0:
        verdict = (
            f"Stability worsened by {abs(score_delta)} pts — consider rolling back recent changes."
        )
    else:
        verdict = (
            "No major stability shift detected. Note that base ping is governed primarily by "
            "physical distance and ISP routing."
        )

    return BaselineComparison(
        before=before,
        after=after,
        avg_delta_ms=avg_delta,
        jitter_delta_ms=jitter_delta,
        loss_delta_pct=loss_delta,
        score_delta=score_delta,
        verdict=verdict,
    )


def ping_once(target: str, seq: int = 1, timeout_ms: int = 1200) -> PingSample:
    """Send a single ICMP echo request via Windows ping.exe and parse RTT."""
    clean_target = (
        sanitize_hostname(target) if not re.match(r"^\d+\.\d+\.\d+\.\d+$", target) else target
    )
    ts = datetime.now().strftime("%H:%M:%S")
    try:
        result = subprocess.run(
            ["ping", "-n", "1", "-w", str(timeout_ms), clean_target],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
            creationflags=CREATE_NO_WINDOW,
        )
        out = f"{result.stdout or ''}\n{result.stderr or ''}"
        match = re.search(
            r"(?:time|temps|zeit)\s*([=<])\s*(\d+(?:[.,]\d+)?)\s*ms",
            out,
            re.IGNORECASE,
        )
        if match:
            rtt = 0.5 if match.group(1) == "<" else float(match.group(2).replace(",", "."))
            return PingSample(
                seq=seq, target=clean_target, rtt_ms=rtt, timed_out=False, timestamp=ts
            )
    except Exception:
        pass
    return PingSample(seq=seq, target=clean_target, rtt_ms=None, timed_out=True, timestamp=ts)


def compare_targets(
    targets: Sequence[tuple[str, str]],
    count: int = 4,
) -> tuple[TargetComparisonRow, ...]:
    """Compare latency, jitter, packet loss, and stability across multiple hosts concurrently."""
    target_list = list(targets)
    if not target_list:
        return ()

    def _probe(item: tuple[str, str]) -> TargetComparisonRow:
        target, label = item
        stats = run_ping(target, label, count=count, timeout_ms=1100)
        score, grade = calculate_stability_score(
            loss_percent=stats.loss_percent,
            jitter_ms=stats.jitter_ms,
            avg_ms=stats.avg_ms,
        )
        return TargetComparisonRow(
            target=target,
            label=label,
            stats=PingSessionStats(
                target=target,
                sent=stats.sent,
                received=stats.received,
                loss_percent=stats.loss_percent,
                min_ms=stats.min_ms,
                avg_ms=stats.avg_ms,
                max_ms=stats.max_ms,
                jitter_ms=stats.jitter_ms,
                stability_score=score,
                grade=grade,
            ),
        )

    with ThreadPoolExecutor(max_workers=min(6, len(target_list))) as pool:
        return tuple(pool.map(_probe, target_list))
