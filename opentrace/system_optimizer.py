"""System Optimizer: safe temp cleanup preview, startup impact, power plans, resource audit, and rollback."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from .hardware import CREATE_NO_WINDOW, format_bytes
from .health import collect_registry_startup_items
from .network_optimizer import ApplyOutcome
from .optimizer_history import (
    OptimizationProposal,
    OptimizationRecord,
    OptimizerHistoryStore,
)

_HIGH_IMPACT_HINTS = (
    "steam",
    "discord",
    "teams",
    "onedrive",
    "spotify",
    "epic",
    "adobe",
    "creative cloud",
    "docker",
    "riot",
    "battle.net",
    "chrome",
    "edge",
)

_MEDIUM_IMPACT_HINTS = (
    "updater",
    "helper",
    "tray",
    "nvidia",
    "amd",
    "razer",
    "logitech",
    "corsair",
    "icue",
)


@dataclass(frozen=True)
class TempSummary:
    target_dir: str
    total_files: int = 0
    aged_files: int = 0
    aged_bytes: int = 0
    sample_names: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class StartupImpactItem:
    name: str
    command: str
    location: str
    impact: str  # "High", "Medium", "Low"
    enabled: bool = True


@dataclass(frozen=True)
class PowerPlanInfo:
    guid: str
    name: str
    active: bool = False


@dataclass(frozen=True)
class ProcessResourceInfo:
    pid: int
    name: str
    memory_mb: float
    cpu_percent: float


@dataclass(frozen=True)
class LargeFileEntry:
    path: str
    size_bytes: int


@dataclass(frozen=True)
class DuplicateGroup:
    size_bytes: int
    sha256_prefix: str
    paths: tuple[str, ...]


@dataclass(frozen=True)
class SystemScanSnapshot:
    health_score: int
    ram_percent: float
    ram_available_bytes: int
    system_drive_free_pct: float
    temp_summary: TempSummary
    startup_items: tuple[StartupImpactItem, ...]
    power_plans: tuple[PowerPlanInfo, ...]
    top_processes: tuple[ProcessResourceInfo, ...]
    proposals: tuple[OptimizationProposal, ...]


def _temp_dir() -> Path:
    return Path(
        os.environ.get("TEMP")
        or os.environ.get("TMP")
        or Path.home() / "AppData" / "Local" / "Temp"
    )


def inspect_temp_files(*, min_age_hours: float = 24.0, temp_dir: Path | None = None) -> TempSummary:
    """Scan user temp folder read-only for aged (>=24h) files safe to clean."""
    root = temp_dir or _temp_dir()
    if not root.is_dir():
        return TempSummary(target_dir=str(root))

    cutoff = time.time() - min_age_hours * 3600.0
    total_files = 0
    aged_files = 0
    aged_bytes = 0
    samples: list[str] = []

    try:
        for entry in root.iterdir():
            try:
                if entry.is_file():
                    total_files += 1
                    st = entry.stat()
                    if st.st_mtime <= cutoff:
                        aged_files += 1
                        aged_bytes += st.st_size
                        if len(samples) < 8:
                            samples.append(entry.name)
            except OSError:
                continue
    except OSError:
        pass

    return TempSummary(
        target_dir=str(root),
        total_files=total_files,
        aged_files=aged_files,
        aged_bytes=aged_bytes,
        sample_names=tuple(samples),
    )


def _startup_approved_map() -> dict[str, bool]:
    status: dict[str, bool] = {}
    try:
        import winreg

        path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            index = 0
            while True:
                try:
                    name, raw, _ = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                if isinstance(raw, (bytes, bytearray)) and len(raw) >= 1:
                    # Windows stores 0x02 (or even) for enabled, 0x03 (or odd) for disabled
                    status[str(name).lower()] = (raw[0] % 2) == 0
    except Exception:
        pass
    return status


def classify_startup_impact(name: str, command: str) -> str:
    combined = f"{name} {command}".lower()
    if any(hint in combined for hint in _HIGH_IMPACT_HINTS):
        return "High"
    if any(hint in combined for hint in _MEDIUM_IMPACT_HINTS):
        return "Medium"
    return "Low"


def inspect_startup_impact() -> tuple[StartupImpactItem, ...]:
    approved = _startup_approved_map()
    items: list[StartupImpactItem] = []
    for raw in collect_registry_startup_items():
        enabled = approved.get(raw.name.lower(), raw.enabled)
        items.append(
            StartupImpactItem(
                name=raw.name,
                command=raw.command,
                location=raw.location,
                impact=classify_startup_impact(raw.name, raw.command),
                enabled=enabled,
            )
        )
    impact_rank = {"High": 0, "Medium": 1, "Low": 2}
    items.sort(key=lambda i: (0 if i.enabled else 1, impact_rank.get(i.impact, 3), i.name.lower()))
    return tuple(items)


def parse_power_plans_output(output: str) -> tuple[PowerPlanInfo, ...]:
    plans: list[PowerPlanInfo] = []
    for line in (output or "").splitlines():
        match = re.search(
            r"Power Scheme GUID:\s*([0-9a-f-]+)\s+\((.+?)\)\s*(\*?)",
            line,
            re.IGNORECASE,
        )
        if match:
            plans.append(
                PowerPlanInfo(
                    guid=match.group(1).strip(),
                    name=match.group(2).strip(),
                    active=bool(match.group(3).strip()),
                )
            )
    return tuple(plans)


def inspect_power_plans() -> tuple[PowerPlanInfo, ...]:
    try:
        res = subprocess.run(
            ["powercfg", "/list"],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
            creationflags=CREATE_NO_WINDOW,
        )
        return parse_power_plans_output(res.stdout or "")
    except Exception:
        return ()


def inspect_top_processes(limit: int = 10) -> tuple[ProcessResourceInfo, ...]:
    procs: list[ProcessResourceInfo] = []
    try:
        for proc in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
            try:
                info = proc.info
                mem = info.get("memory_info")
                mem_mb = round((mem.rss / (1024 * 1024)), 1) if mem else 0.0
                cpu = round(float(info.get("cpu_percent") or 0.0), 1)
                name = str(info.get("name") or "")
                if not name or name.lower() == "system idle process":
                    continue
                procs.append(
                    ProcessResourceInfo(
                        pid=int(info["pid"]),
                        name=name,
                        memory_mb=mem_mb,
                        cpu_percent=cpu,
                    )
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except Exception:
        return ()
    procs.sort(key=lambda p: (p.memory_mb, p.cpu_percent), reverse=True)
    return tuple(procs[:limit])


def find_large_files(
    root_dir: Path | str,
    *,
    min_mb: int = 100,
    limit: int = 20,
) -> tuple[LargeFileEntry, ...]:
    root = Path(root_dir)
    if not root.is_dir():
        return ()
    threshold = min_mb * 1024 * 1024
    found: list[LargeFileEntry] = []
    for current, _, files in os.walk(root):
        for fname in files:
            fpath = Path(current) / fname
            try:
                size = fpath.stat().st_size
                if size >= threshold:
                    found.append(LargeFileEntry(path=str(fpath), size_bytes=size))
            except OSError:
                continue
    found.sort(key=lambda f: f.size_bytes, reverse=True)
    return tuple(found[:limit])


def find_duplicate_files(
    root_dir: Path | str,
    *,
    min_kb: int = 256,
    max_files: int = 1500,
) -> tuple[DuplicateGroup, ...]:
    """Find exact duplicate files by size + SHA-256 inside a user-specified directory."""
    root = Path(root_dir)
    if not root.is_dir():
        return ()
    min_bytes = min_kb * 1024
    by_size: dict[int, list[Path]] = defaultdict(list)
    seen_files = 0
    for current, _, files in os.walk(root):
        for fname in files:
            if seen_files >= max_files:
                break
            fpath = Path(current) / fname
            try:
                size = fpath.stat().st_size
                if size >= min_bytes:
                    by_size[size].append(fpath)
                    seen_files += 1
            except OSError:
                continue

    groups: list[DuplicateGroup] = []
    for size, paths in by_size.items():
        if len(paths) < 2:
            continue
        by_hash: dict[str, list[str]] = defaultdict(list)
        for path in paths:
            try:
                digest = hashlib.sha256()
                with path.open("rb") as fh:
                    while chunk := fh.read(65536):
                        digest.update(chunk)
                by_hash[digest.hexdigest()].append(str(path))
            except OSError:
                continue
        for hex_digest, dup_paths in by_hash.items():
            if len(dup_paths) >= 2:
                groups.append(
                    DuplicateGroup(
                        size_bytes=size,
                        sha256_prefix=hex_digest[:12],
                        paths=tuple(dup_paths),
                    )
                )
    groups.sort(key=lambda g: g.size_bytes * len(g.paths), reverse=True)
    return tuple(groups[:20])


def build_system_proposals(
    *,
    ram_percent: float,
    system_drive_free_pct: float,
    temp_summary: TempSummary,
    startup_items: tuple[StartupImpactItem, ...],
    power_plans: tuple[PowerPlanInfo, ...],
) -> tuple[int, tuple[OptimizationProposal, ...]]:
    """Compute System Health Score and safe, explained proposals."""
    score = 100
    proposals: list[OptimizationProposal] = []

    if ram_percent >= 88.0:
        score -= 15
    elif ram_percent >= 78.0:
        score -= 7

    if system_drive_free_pct < 10.0:
        score -= 20
    elif system_drive_free_pct < 18.0:
        score -= 8

    if temp_summary.aged_bytes >= 25 * 1024 * 1024:
        score -= 5
    if temp_summary.aged_files > 0:
        proposals.append(
            OptimizationProposal(
                action_id="clean_aged_temp",
                module="system",
                title=(
                    f"Clean {temp_summary.aged_files} aged temp file(s) "
                    f"({format_bytes(temp_summary.aged_bytes)})"
                ),
                risk="low",
                explanation=(
                    f"Removes files older than 24 hours inside {temp_summary.target_dir}. "
                    "In-use files are skipped automatically; Windows and apps never need stale temp files."
                ),
                command_preview=f"Remove >=24h old files in {temp_summary.target_dir}",
                reversible=False,
                compatible=True,
                current_value=f"{temp_summary.aged_files} files ({format_bytes(temp_summary.aged_bytes)})",
                proposed_value="0 aged temp files",
                params={"temp_dir": temp_summary.target_dir},
            )
        )

    high_enabled = [
        s for s in startup_items if s.enabled and s.impact == "High" and s.location == "HKCU Run"
    ]
    if len(high_enabled) >= 2:
        score -= 8
    for item in high_enabled[:3]:
        proposals.append(
            OptimizationProposal(
                action_id="disable_hkcu_startup",
                module="system",
                title=f"Disable high-impact boot item: {item.name}",
                risk="low",
                explanation=(
                    "Marks this user startup entry as Disabled via Windows' official StartupApproved "
                    "flag (the same toggle Task Manager uses). The app still runs normally when opened manually."
                ),
                command_preview=f"Disable HKCU StartupApproved entry for {item.name}",
                reversible=True,
                compatible=True,
                current_value="Enabled on login",
                proposed_value="Disabled on login",
                params={"name": item.name},
            )
        )

    active_plan = next((p for p in power_plans if p.active), None)
    balanced_plan = next((p for p in power_plans if "balanced" in p.name.lower()), None)
    if (
        active_plan is not None
        and "power saver" in active_plan.name.lower()
        and balanced_plan is not None
    ):
        score -= 8
        proposals.append(
            OptimizationProposal(
                action_id="set_power_plan",
                module="system",
                title=f"Switch Power Plan from {active_plan.name} to {balanced_plan.name}",
                risk="low",
                explanation=(
                    "Power Saver caps CPU clock scaling aggressively. Balanced lets Windows boost "
                    "on demand while idling efficiently. Fully reversible."
                ),
                command_preview=f"powercfg /setactive {balanced_plan.guid}",
                reversible=True,
                compatible=True,
                current_value=active_plan.name,
                proposed_value=balanced_plan.name,
                params={
                    "target_guid": balanced_plan.guid,
                    "target_name": balanced_plan.name,
                    "previous_guid": active_plan.guid,
                    "previous_name": active_plan.name,
                },
            )
        )

    return max(0, min(100, score)), tuple(proposals)


def scan_system_optimizations() -> SystemScanSnapshot:
    mem = psutil.virtual_memory()
    try:
        sys_drive = os.environ.get("SYSTEMDRIVE", "C:") + "\\"
        usage = psutil.disk_usage(sys_drive)
        free_pct = round((usage.free / usage.total) * 100.0, 1) if usage.total else 100.0
    except Exception:
        free_pct = 100.0

    with ThreadPoolExecutor(max_workers=4) as pool:
        fut_temp = pool.submit(inspect_temp_files)
        fut_startup = pool.submit(inspect_startup_impact)
        fut_plans = pool.submit(inspect_power_plans)
        fut_procs = pool.submit(inspect_top_processes)

        temp_summary = fut_temp.result()
        startup = fut_startup.result()
        plans = fut_plans.result()
        procs = fut_procs.result()
    score, proposals = build_system_proposals(
        ram_percent=float(mem.percent),
        system_drive_free_pct=free_pct,
        temp_summary=temp_summary,
        startup_items=startup,
        power_plans=plans,
    )
    return SystemScanSnapshot(
        health_score=score,
        ram_percent=float(mem.percent),
        ram_available_bytes=int(mem.available),
        system_drive_free_pct=free_pct,
        temp_summary=temp_summary,
        startup_items=startup,
        power_plans=plans,
        top_processes=procs,
        proposals=proposals,
    )


def _set_hkcu_startup_enabled(name: str, enabled: bool) -> tuple[bool, str]:
    try:
        import winreg

        path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            payload = (b"\x02" if enabled else b"\x03") + (b"\x00" * 11)
            winreg.SetValueEx(key, name, 0, winreg.REG_BINARY, payload)
        return True, f"{'Enabled' if enabled else 'Disabled'} {name} in StartupApproved."
    except Exception as exc:
        return False, str(exc)


def apply_system_proposal(
    proposal: OptimizationProposal,
    history_store: OptimizerHistoryStore,
    *,
    dry_run: bool = False,
) -> ApplyOutcome:
    if dry_run:
        return ApplyOutcome(
            True,
            True,
            f"[Dry-Run] {proposal.title}\nAction: {proposal.command_preview}\n"
            f"Change: {proposal.current_value} -> {proposal.proposed_value}",
        )

    if proposal.action_id == "clean_aged_temp":
        root = Path(str(proposal.params.get("temp_dir") or _temp_dir()))
        cutoff = time.time() - 24 * 3600.0
        removed = 0
        reclaimed = 0
        if root.is_dir():
            for entry in root.iterdir():
                try:
                    if entry.is_file():
                        st = entry.stat()
                        if st.st_mtime <= cutoff:
                            entry.unlink()
                            removed += 1
                            reclaimed += st.st_size
                except OSError:
                    continue
        rec = history_store.record_change(
            module="system",
            action_id="clean_aged_temp",
            title=proposal.title,
            risk=proposal.risk,
            explanation=proposal.explanation,
            before_state={"temp_dir": str(root), "before": proposal.current_value},
            after_state={"removed_files": removed, "reclaimed_bytes": reclaimed},
            before_metric=proposal.current_value,
            after_metric=f"Removed {removed} file(s), freed {format_bytes(reclaimed)}",
            reversible=False,
        )
        return ApplyOutcome(
            True,
            False,
            f"Cleaned {removed} aged temp file(s), freeing {format_bytes(reclaimed)}.",
            record=rec,
        )

    if proposal.action_id == "disable_hkcu_startup":
        name = str(proposal.params.get("name") or "")
        ok, msg = _set_hkcu_startup_enabled(name, enabled=False)
        if not ok:
            return ApplyOutcome(False, False, f"Failed to disable startup item: {msg}")
        rec = history_store.record_change(
            module="system",
            action_id="disable_hkcu_startup",
            title=proposal.title,
            risk=proposal.risk,
            explanation=proposal.explanation,
            before_state={"name": name, "enabled": True},
            after_state={"name": name, "enabled": False},
            before_metric="Enabled",
            after_metric="Disabled",
            reversible=True,
        )
        return ApplyOutcome(True, False, msg, record=rec)

    if proposal.action_id == "set_power_plan":
        target_guid = str(proposal.params.get("target_guid") or "")
        target_name = str(proposal.params.get("target_name") or target_guid)
        prev_guid = str(proposal.params.get("previous_guid") or "")
        prev_name = str(proposal.params.get("previous_name") or prev_guid)
        res = subprocess.run(
            ["powercfg", "/setactive", target_guid],
            capture_output=True,
            check=False,
            text=True,
            timeout=8,
            creationflags=CREATE_NO_WINDOW,
        )
        if res.returncode != 0:
            return ApplyOutcome(False, False, f"powercfg failed: {res.stderr or res.stdout}")
        rec = history_store.record_change(
            module="system",
            action_id="set_power_plan",
            title=proposal.title,
            risk=proposal.risk,
            explanation=proposal.explanation,
            before_state={"guid": prev_guid, "name": prev_name},
            after_state={"guid": target_guid, "name": target_name},
            before_metric=prev_name,
            after_metric=target_name,
            reversible=bool(prev_guid),
        )
        return ApplyOutcome(True, False, f"Active power plan set to {target_name}.", record=rec)

    return ApplyOutcome(False, False, f"Unknown system action: {proposal.action_id}")


def rollback_system_record(
    record: OptimizationRecord,
    history_store: OptimizerHistoryStore,
) -> ApplyOutcome:
    if not record.reversible or record.rolled_back:
        return ApplyOutcome(
            False, False, "This change is not reversible or was already rolled back."
        )

    if record.action_id == "disable_hkcu_startup":
        name = str(record.before_state.get("name") or "")
        ok, msg = _set_hkcu_startup_enabled(name, enabled=True)
        if not ok:
            return ApplyOutcome(False, False, f"Rollback failed: {msg}")
        updated = history_store.mark_rolled_back(record.id)
        return ApplyOutcome(True, False, f"Re-enabled startup item {name}.", record=updated)

    if record.action_id == "set_power_plan":
        prev_guid = str(record.before_state.get("guid") or "")
        prev_name = str(record.before_state.get("name") or prev_guid)
        res = subprocess.run(
            ["powercfg", "/setactive", prev_guid],
            capture_output=True,
            check=False,
            text=True,
            timeout=8,
            creationflags=CREATE_NO_WINDOW,
        )
        if res.returncode != 0:
            return ApplyOutcome(False, False, f"Rollback failed: {res.stderr or res.stdout}")
        updated = history_store.mark_rolled_back(record.id)
        return ApplyOutcome(True, False, f"Restored power plan to {prev_name}.", record=updated)

    return ApplyOutcome(False, False, f"No automatic rollback handler for {record.action_id}.")
