"""Windows Event Viewer reader, smart log analyzer, and read-only PE DLL checker."""

from __future__ import annotations

import os
import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .analyzer import analyze
from .hardware import run_powershell_json

_TIMESTAMP_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?|\d{2}:\d{2}:\d{2})\b"
)
_ERROR_LINE_RE = re.compile(
    r"\b(error|critical|fatal|exception|failed|crash|fault|bugcheck|0x[0-9a-f]{4,16})\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class WindowsEvent:
    timestamp: str
    log_name: str
    level: str
    event_id: int
    source: str
    message: str


@dataclass(frozen=True)
class LogErrorGroup:
    signature: str
    sample_line: str
    count: int
    first_seen: str = ""
    last_seen: str = ""
    matched_id: str = ""
    matched_title: str = ""


@dataclass(frozen=True)
class LogAnalysisSummary:
    source_name: str
    total_lines: int
    error_lines: int
    groups: tuple[LogErrorGroup, ...] = field(default_factory=tuple)
    detected_codes: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class PeDependencyReport:
    target_path: str
    architecture: str
    imported_dlls: tuple[str, ...] = field(default_factory=tuple)
    missing_dlls: tuple[str, ...] = field(default_factory=tuple)
    error: str = ""


def _parse_event_time(raw: Any) -> str:
    if not raw:
        return ""
    text = str(raw).strip()
    match = re.search(r"Date\((\d+)\)", text)
    if match:
        try:
            return datetime.fromtimestamp(int(match.group(1)) / 1000).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return text
    return text.replace("T", " ")[:19]


def parse_events_payload(payload: Any) -> tuple[WindowsEvent, ...]:
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return ()

    events: list[WindowsEvent] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        msg = re.sub(r"\s+", " ", str(item.get("Message") or "")).strip()
        if not msg:
            continue
        try:
            event_id = int(item.get("Id") or 0)
        except (TypeError, ValueError):
            event_id = 0
        level_num = item.get("Level")
        level = "Critical" if level_num == 1 else "Error"
        events.append(
            WindowsEvent(
                timestamp=_parse_event_time(item.get("TimeCreated")),
                log_name=str(item.get("LogName") or "System"),
                level=level,
                event_id=event_id,
                source=str(item.get("ProviderName") or "Windows"),
                message=msg[:500],
            )
        )
    return tuple(events)


def collect_recent_events(limit: int = 35) -> tuple[WindowsEvent, ...]:
    """Read recent Critical and Error events from Windows System & Application logs."""
    script = (
        f"$events = Get-WinEvent -FilterHashtable @{{LogName=@('System','Application'); Level=@(1,2)}} "
        f"-MaxEvents {int(limit)} -ErrorAction SilentlyContinue | "
        "Select-Object TimeCreated,LogName,Level,Id,ProviderName,Message; "
        "@($events) | ConvertTo-Json -Depth 3 -Compress"
    )
    return parse_events_payload(run_powershell_json(script, timeout=20))


def _normalize_log_signature(line: str) -> str:
    sig = _TIMESTAMP_RE.sub("", line).strip()
    sig = re.sub(r"\b\d{3,}\b", "<N>", sig)
    sig = re.sub(r"\s+", " ", sig)
    return sig[:140]


def analyze_log_text(text: str, source_name: str = "Log input") -> LogAnalysisSummary:
    """Group repeated errors, extract timestamps, and map lines to OpenTrace error rules."""
    lines = (text or "").splitlines()
    groups_map: dict[str, dict[str, Any]] = {}
    code_counter: Counter[str] = Counter()
    error_count = 0

    for raw_line in lines:
        line = raw_line.strip()
        if not line or not _ERROR_LINE_RE.search(line):
            continue
        error_count += 1
        ts_match = _TIMESTAMP_RE.search(line)
        ts = ts_match.group(0) if ts_match else ""
        sig = _normalize_log_signature(line)

        for code in re.findall(r"0x[0-9a-f]{4,16}", line, re.IGNORECASE):
            code_counter[code.lower()] += 1

        bucket = groups_map.get(sig)
        if bucket is None:
            diagnosis = analyze(line)
            matched_id = diagnosis.entry.id if diagnosis and diagnosis.entry else ""
            matched_title = diagnosis.entry.title if diagnosis and diagnosis.entry else ""
            groups_map[sig] = {
                "sample": line[:260],
                "count": 1,
                "first": ts,
                "last": ts,
                "matched_id": matched_id,
                "matched_title": matched_title,
            }
        else:
            bucket["count"] += 1
            if ts:
                if not bucket["first"]:
                    bucket["first"] = ts
                bucket["last"] = ts

    groups = [
        LogErrorGroup(
            signature=sig,
            sample_line=data["sample"],
            count=data["count"],
            first_seen=data["first"],
            last_seen=data["last"],
            matched_id=data["matched_id"],
            matched_title=data["matched_title"],
        )
        for sig, data in groups_map.items()
    ]
    groups.sort(key=lambda g: (g.count, 1 if g.matched_id else 0), reverse=True)

    return LogAnalysisSummary(
        source_name=source_name,
        total_lines=len(lines),
        error_lines=error_count,
        groups=tuple(groups[:25]),
        detected_codes=tuple(code for code, _ in code_counter.most_common(12)),
    )


def format_log_summary_markdown(summary: LogAnalysisSummary) -> str:
    lines = [
        f"# OpenTrace Log Analysis — {summary.source_name}",
        f"- Lines scanned: {summary.total_lines}",
        f"- Error/warning lines: {summary.error_lines}",
        f"- Unique error groups: {len(summary.groups)}",
    ]
    if summary.detected_codes:
        lines.append(f"- Detected hex codes: {', '.join(summary.detected_codes)}")
    lines.append("")
    for index, group in enumerate(summary.groups, start=1):
        when = (
            f" ({group.first_seen} .. {group.last_seen})"
            if group.first_seen and group.last_seen and group.first_seen != group.last_seen
            else (f" ({group.first_seen})" if group.first_seen else "")
        )
        lines.append(f"## {index}. [{group.count}x]{when}")
        if group.matched_title:
            lines.append(f"- **Likely match:** {group.matched_title}")
        lines.append(f"- **Sample:** `{group.sample_line}`")
    return "\n".join(lines)


def _rva_to_offset(rva: int, sections: list[tuple[int, int, int, int]]) -> int | None:
    for virt_addr, virt_size, raw_ptr, raw_size in sections:
        span = max(virt_size, raw_size)
        if virt_addr <= rva < virt_addr + span:
            return raw_ptr + (rva - virt_addr)
    return None


def _read_cstr(data: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(data):
        return ""
    end = data.find(b"\x00", offset)
    if end == -1:
        end = len(data)
    return data[offset:end].decode("ascii", errors="replace")


def parse_pe_imported_dlls(data: bytes) -> tuple[str, tuple[str, ...]]:
    """Read PE/PE32+ import directory DLL names purely from file bytes."""
    if len(data) < 64 or data[:2] != b"MZ":
        raise ValueError("Not a valid Windows PE executable or DLL")
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_offset + 24 > len(data) or data[pe_offset : pe_offset + 4] != b"PE\x00\x00":
        raise ValueError("Missing PE header signature")

    coff_offset = pe_offset + 4
    _, num_sections, _, _, _, opt_size, _ = struct.unpack_from("<HHIIIHH", data, coff_offset)
    opt_offset = coff_offset + 20
    if opt_offset + opt_size > len(data):
        raise ValueError("Truncated PE optional header")

    magic = struct.unpack_from("<H", data, opt_offset)[0]
    if magic == 0x10B:
        arch = "x86 (32-bit)"
        data_dir_offset = opt_offset + 96
    elif magic == 0x20B:
        arch = "x64 (64-bit)"
        data_dir_offset = opt_offset + 112
    else:
        raise ValueError(f"Unsupported PE optional magic: 0x{magic:x}")

    import_rva, _ = struct.unpack_from("<II", data, data_dir_offset + 8)
    if import_rva == 0:
        return arch, ()

    sec_offset = opt_offset + opt_size
    sections: list[tuple[int, int, int, int]] = []
    for i in range(num_sections):
        entry_off = sec_offset + i * 40
        if entry_off + 40 > len(data):
            break
        virt_size, virt_addr, raw_size, raw_ptr = struct.unpack_from("<IIII", data, entry_off + 8)
        sections.append((virt_addr, virt_size, raw_ptr, raw_size))

    imp_offset = _rva_to_offset(import_rva, sections)
    if imp_offset is None:
        return arch, ()

    dlls: list[str] = []
    while imp_offset + 20 <= len(data):
        orig_first_thunk, _, _, name_rva, first_thunk = struct.unpack_from(
            "<IIIII", data, imp_offset
        )
        if orig_first_thunk == 0 and name_rva == 0 and first_thunk == 0:
            break
        name_off = _rva_to_offset(name_rva, sections)
        if name_off is not None:
            dll_name = _read_cstr(data, name_off).strip()
            if dll_name and dll_name not in dlls:
                dlls.append(dll_name)
        imp_offset += 20

    return arch, tuple(dlls)


def inspect_pe_imports(file_path: Path | str) -> PeDependencyReport:
    """Inspect a Windows .exe or .dll for missing DLL dependencies locally."""
    path = Path(file_path)
    try:
        data = path.read_bytes()
        arch, dlls = parse_pe_imported_dlls(data)
    except Exception as exc:
        return PeDependencyReport(target_path=str(path), architecture="Unknown", error=str(exc))

    search_dirs: list[Path] = [path.parent]
    win_dir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    if arch.startswith("x86"):
        search_dirs.extend([win_dir / "SysWOW64", win_dir / "System32", win_dir])
    else:
        search_dirs.extend([win_dir / "System32", win_dir])
    for part in os.environ.get("PATH", "").split(os.pathsep):
        if part.strip():
            search_dirs.append(Path(part.strip()))

    missing: list[str] = []
    for dll in dlls:
        low = dll.lower()
        if low.startswith(("api-ms-win-", "ext-ms-win-")):
            continue
        found = any((directory / dll).exists() for directory in search_dirs)
        if not found:
            missing.append(dll)

    return PeDependencyReport(
        target_path=str(path),
        architecture=arch,
        imported_dlls=dlls,
        missing_dlls=tuple(missing),
    )
