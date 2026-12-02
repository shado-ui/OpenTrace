"""SQLite-backed local and community troubleshooting fix library."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

CATEGORIES: tuple[str, ...] = (
    "All",
    "Boot & BSOD",
    "Graphics",
    "Network",
    "Windows Update",
    "Storage",
    "Audio & USB",
    "Apps & Runtimes",
    "My Fixes",
)


@dataclass(frozen=True)
class FixEntry:
    id: str
    title: str
    category: str
    symptom: str
    cause: str
    steps: tuple[str, ...]
    tags: tuple[str, ...]
    error_codes: tuple[str, ...]
    author: str = "OpenTrace community"
    source: str = "bundled"  # "bundled", "community", "local"
    upvotes: int = 0
    worked_count: int = 0
    user_voted: bool = False
    user_worked: bool = False
    verified: bool = True
    created_at: str = ""


SEED_FIXES: tuple[FixEntry, ...] = (
    FixEntry(
        id="ddu-gpu-black-screen",
        title="Clean GPU driver reinstall with DDU for black screens & TDR crashes",
        category="Graphics",
        symptom="Screen flickers black, driver stops responding, or BSOD with VIDEO_TDR_FAILURE (0x00000116).",
        cause="Leftover registry keys or shader caches from previous GPU drivers conflict with the new driver.",
        steps=(
            "Download the latest WHQL driver installer from NVIDIA, AMD, or Intel and save it locally.",
            "Download Display Driver Uninstaller (DDU) and boot into Windows Safe Mode (Shift + Restart > Troubleshoot > Startup Settings).",
            "Run DDU, select GPU, and choose 'Clean and restart' (disconnect internet briefly so Windows Update does not auto-install an older driver).",
            "Install the downloaded GPU driver using Clean/Custom install, then reboot normally.",
        ),
        tags=("gpu", "nvidia", "amd", "tdr", "black-screen", "ddu"),
        error_codes=("0x00000116", "0x00000113"),
        upvotes=42,
        worked_count=31,
        created_at="2026-01-15",
    ),
    FixEntry(
        id="vcredist-0xc000007b-repair",
        title="Fix 0xc000007b application launch crashes by repairing Visual C++ x86 & x64",
        category="Apps & Runtimes",
        symptom="Games or desktop apps refuse to open with 'The application was unable to start correctly (0xc000007b)'.",
        cause="A 32-bit DLL was loaded into a 64-bit process (or vice versa), or Visual C++ runtimes are missing/corrupt.",
        steps=(
            "Open Settings > Apps > Installed apps and look for Microsoft Visual C++ 2015-2022 Redistributable.",
            "Install BOTH the x64 (vc_redist.x64.exe) and x86 (vc_redist.x86.exe) packages from Microsoft — 64-bit Windows needs both.",
            "If an existing Visual C++ entry fails to upgrade, click Modify > Repair and reboot.",
            "Remove any manually copied DLL files (such as msvcp140.dll or xinput1_3.dll) from the app's own folder.",
        ),
        tags=("dll", "vcredist", "gaming", "launch-error"),
        error_codes=("0xc000007b", "0xc0000142"),
        upvotes=38,
        worked_count=29,
        created_at="2026-01-18",
    ),
    FixEntry(
        id="wifi-missing-after-sleep",
        title="Restore Wi-Fi adapter disappearing after Sleep or Modern Standby",
        category="Network",
        symptom="Wi-Fi vanishes from Quick Settings or shows Code 10 / Code 43 after waking the laptop/PC.",
        cause="Aggressive PCIe/USB power saving and Windows Fast Startup leave the Wi-Fi card in an uninitialized state.",
        steps=(
            "Hold Shift + Click Restart (or run shutdown /r /t 0) to perform a full cold kernel reload instead of Fast Startup.",
            "Open Device Manager > Network adapters > your Wi-Fi adapter > Properties > Power Management.",
            "Uncheck 'Allow the computer to turn off this device to save power'.",
            "Disable Fast Startup in Control Panel > Power Options > Choose what the power buttons do.",
            "Install the latest WLAN driver directly from your laptop/motherboard vendor or Intel.",
        ),
        tags=("wifi", "sleep", "standby", "code-10", "code-43"),
        error_codes=("code 10", "code 43"),
        upvotes=27,
        worked_count=22,
        created_at="2026-01-20",
    ),
    FixEntry(
        id="dns-flush-and-switch",
        title="Fix DNS_PROBE_FINISHED_NXDOMAIN and intermittent site loading",
        category="Network",
        symptom="Browsers report DNS_PROBE_FINISHED_NXDOMAIN or sites fail to resolve while downloads/ping to IPs work.",
        cause="Stale Windows DNS cache or an unresponsive ISP/router DNS forwarder.",
        steps=(
            "Run OpenTrace's Network diagnostics tab to confirm whether 1.1.1.1/8.8.8.8 succeed while System DNS fails.",
            "Open a terminal and run: ipconfig /flushdns",
            "In Windows Settings > Network & internet > Wi-Fi/Ethernet > DNS server assignment, switch from Automatic to Manual.",
            "Set Preferred DNS to 1.1.1.1 (Cloudflare) or 8.8.8.8 (Google) with DNS over HTTPS enabled.",
        ),
        tags=("dns", "browser", "nxdomain", "cloudflare"),
        error_codes=("dns_probe_finished_nxdomain", "err_name_not_resolved"),
        upvotes=34,
        worked_count=28,
        created_at="2026-01-22",
    ),
    FixEntry(
        id="windows-update-cache-reset",
        title="Unstick Windows Update downloads and 0x80073712 / 0x80240xxx errors",
        category="Windows Update",
        symptom="Windows Update hangs at 0% or 100%, or fails repeatedly with 0x80073712 / 0x8024a105.",
        cause="Corrupted SoftwareDistribution cache or damaged Windows component store.",
        steps=(
            "Open an elevated terminal and repair the component store: DISM /Online /Cleanup-Image /RestoreHealth",
            "Run system file verification: sfc /scannow",
            "Stop update services: net stop wuauserv && net stop bits",
            "Rename C:\\Windows\\SoftwareDistribution to SoftwareDistribution.bak, then run: net start wuauserv && net start bits",
            "Reboot and check for updates again.",
        ),
        tags=("windows-update", "dism", "sfc", "softwaredistribution"),
        error_codes=("0x80073712", "0x800f081f", "0x80070422"),
        upvotes=31,
        worked_count=24,
        created_at="2026-01-25",
    ),
    FixEntry(
        id="ahci-raid-after-bios-update",
        title="Fix INACCESSIBLE_BOOT_DEVICE (0x0000007B) right after a BIOS update",
        category="Boot & BSOD",
        symptom="Windows blue-screens at startup with INACCESSIBLE_BOOT_DEVICE after updating or resetting BIOS.",
        cause="The BIOS reset switched SATA/NVMe storage mode between AHCI and Intel RST/VMD/RAID.",
        steps=(
            "Enter BIOS/UEFI setup (Del or F2 at boot) and open Storage / SATA / VMD configuration.",
            "If it is set to RAID / Intel VMD, switch it to AHCI (or vice versa, matching how Windows was originally installed).",
            "Save BIOS settings and reboot to confirm Windows boots cleanly.",
            "Before switching modes permanently later, boot into Safe Mode once so Windows loads the matching storage driver.",
        ),
        tags=("bios", "nvme", "ahci", "raid", "vmd", "bsod"),
        error_codes=("0x0000007b", "inaccessible_boot_device"),
        upvotes=29,
        worked_count=25,
        created_at="2026-01-28",
    ),
    FixEntry(
        id="usb-disconnect-selective-suspend",
        title="Stop external USB drives and hubs from disconnecting under load",
        category="Audio & USB",
        symptom="External SSDs, audio interfaces, or mice chime disconnect/reconnect randomly.",
        cause="Windows USB selective suspend puts busy or poorly powered ports to sleep, or front-panel headers drop voltage.",
        steps=(
            "Plug high-draw USB devices (SSDs, audio interfaces, capture cards) directly into rear motherboard ports.",
            "Open Control Panel > Power Options > Change plan settings > Change advanced power settings > USB settings.",
            "Set 'USB selective suspend setting' to Disabled.",
            "In Device Manager > Universal Serial Bus controllers, uncheck 'Allow the computer to turn off this device to save power' on USB Root Hubs.",
        ),
        tags=("usb", "disconnect", "power", "audio-interface"),
        error_codes=("code 43", "code 45"),
        upvotes=21,
        worked_count=17,
        created_at="2026-02-01",
    ),
    FixEntry(
        id="xmp-expo-memory-instability",
        title="Diagnose random 0xc0000005 crashes and MEMORY_MANAGEMENT with XMP/EXPO",
        category="Boot & BSOD",
        symptom="Games crash to desktop with 0xc0000005 or PC BSODs with MEMORY_MANAGEMENT / IRQL_NOT_LESS_OR_EQUAL.",
        cause="Factory XMP/EXPO memory profiles exceed what the CPU memory controller or 4-DIMM motherboard handles stably.",
        steps=(
            "Enter BIOS and temporarily disable XMP/EXPO (running RAM at JEDEC default speed) to test stability.",
            "Run Windows Memory Diagnostic (mdsched.exe) or MemTest86 overnight.",
            "Ensure RAM sticks are in the motherboard's primary A2/B2 slots when using two modules.",
            "Update motherboard BIOS to get newer AGESA / memory compatibility tables before re-enabling XMP/EXPO.",
        ),
        tags=("ram", "xmp", "expo", "crash-to-desktop", "bsod"),
        error_codes=("0xc0000005", "0x0000001a", "0x0000000a"),
        upvotes=36,
        worked_count=27,
        created_at="2026-02-04",
    ),
    FixEntry(
        id="wsl-hyperv-virtualization-enable",
        title="Fix WSL2 / Docker / VM error 0x80370102 (Virtualization disabled)",
        category="Apps & Runtimes",
        symptom="WSL2, Docker Desktop, or Hyper-V refuses to launch with 0x80370102.",
        cause="CPU hardware virtualization (Intel VT-x or AMD SVM) is off in BIOS or Virtual Machine Platform is disabled.",
        steps=(
            "Open Task Manager > Performance > CPU and check whether 'Virtualization' says Enabled.",
            "If Disabled, reboot into BIOS and enable Intel Virtualization Technology (VT-x) or AMD SVM Mode.",
            "Open 'Turn Windows features on or off' and ensure 'Virtual Machine Platform' is checked.",
            "Reboot and run: wsl --update",
        ),
        tags=("wsl", "docker", "hyper-v", "virtualization", "bios"),
        error_codes=("0x80370102",),
        upvotes=24,
        worked_count=20,
        created_at="2026-02-06",
    ),
    FixEntry(
        id="bluetooth-handsfree-audio-quality",
        title="Fix muffled / mono Bluetooth headphone audio when mic is active",
        category="Audio & USB",
        symptom="Bluetooth headphones sound crisp in music, then suddenly turn tinny/mono when launching a game or call.",
        cause="Bluetooth switches from A2DP stereo playback to the low-bandwidth Hands-Free Profile (HFP) whenever an app opens the headset mic.",
        steps=(
            "Use a separate USB or desk microphone for voice chat so Windows keeps headphones in Stereo (A2DP) mode.",
            "Open Control Panel > Sound > Recording tab and disable the Bluetooth Hands-Free microphone.",
            "Alternatively, open Device Manager / Devices & Printers > headphone Properties > Services and uncheck 'Handsfree Telephony'.",
        ),
        tags=("bluetooth", "audio", "headset", "hands-free"),
        error_codes=(),
        upvotes=33,
        worked_count=28,
        created_at="2026-02-08",
    ),
    FixEntry(
        id="displayport-no-signal-wake",
        title="Fix DisplayPort monitor 'No Signal' or slow wake from sleep",
        category="Graphics",
        symptom="Main DisplayPort monitor stays black on wake or rearranges desktop windows every time the screen sleeps.",
        cause="Monitor Deep Sleep turns off DisplayPort hot-plug detection (HPD), or a non-certified DP cable drops link training.",
        steps=(
            "Open your monitor's on-screen menu (OSD) and disable 'DisplayPort Deep Sleep' or 'Power Saving Standby' if present.",
            "Set Input Source manually to DisplayPort instead of Auto-Scan.",
            "Test with a VESA-certified DisplayPort 1.4/2.1 cable under 2 meters (avoid passive adapters).",
            "Press Win+Ctrl+Shift+B to reset the Windows graphics display pipeline without rebooting.",
        ),
        tags=("displayport", "monitor", "sleep", "no-signal"),
        error_codes=(),
        upvotes=19,
        worked_count=14,
        created_at="2026-02-10",
    ),
    FixEntry(
        id="disk-100-percent-usage-check",
        title="Troubleshoot persistent 100% disk active time and slow boot",
        category="Storage",
        symptom="Task Manager shows Disk 0 pinned at 100% active time even when idle.",
        cause="Windows is installed on a mechanical HDD, an SSD is nearly full/failing, or runaway indexing/pagefile thrashing is occurring.",
        steps=(
            "Open Resource Monitor (resmon.exe) > Disk tab to see which process and file path is generating the I/O.",
            "Check free space on C: — keep at least 15% free on NVMe/SATA SSDs so wear-leveling and TRIM work properly.",
            "Check drive health/SMART status (CrystalDiskInfo or wmic diskdrive get status) for reallocated sectors.",
            "Run chkdsk C: /scan in an elevated terminal (non-destructive online scan) to check NTFS health.",
        ),
        tags=("ssd", "hdd", "disk-100", "ntfs", "slow"),
        error_codes=("0x0000007a", "0x000000ed"),
        upvotes=26,
        worked_count=18,
        created_at="2026-02-12",
    ),
    FixEntry(
        id="xbox-store-0x80070005-repair",
        title="Fix Microsoft Store & Xbox app permission failure (0x80070005)",
        category="Apps & Runtimes",
        symptom="Microsoft Store downloads fail immediately with 0x80070005 or Xbox Gaming Services refuses to update.",
        cause="Corrupted Store cache, broken Gaming Services registration, or wrong system clock.",
        steps=(
            "Verify Windows Date & Time is set to 'Set time automatically' and click Sync now.",
            "Press Win+R, run wsreset.exe, and wait for the Store window to reopen cleanly.",
            "In Settings > System > Troubleshoot > Other troubleshooters, run Windows Store Apps.",
            "Repair/Reset 'Microsoft Store' and 'Gaming Services' under Settings > Apps > Installed apps.",
        ),
        tags=("microsoft-store", "xbox", "permissions", "wsreset"),
        error_codes=("0x80070005",),
        upvotes=22,
        worked_count=16,
        created_at="2026-02-14",
    ),
    FixEntry(
        id="dism-source-0x800f081f",
        title="Resolve DISM /RestoreHealth failing with 0x800f081f (source files not found)",
        category="Windows Update",
        symptom="DISM /Online /Cleanup-Image /RestoreHealth stops at ~62% with error 0x800f081f.",
        cause="Windows Update cannot supply the matching repair payload, or the local component store needs a mounted Windows ISO.",
        steps=(
            "Ensure Windows Update service is running and you have an active internet connection.",
            "Download the official Windows 11/10 ISO matching your exact edition and mount it by double-clicking in File Explorer.",
            "Run DISM pointing to the mounted drive letter (replace X:): DISM /Online /Cleanup-Image /RestoreHealth /Source:X:\\sources\\install.wim /LimitAccess",
            "Re-run sfc /scannow afterward to repair any remaining protected files.",
        ),
        tags=("dism", "sfc", "iso", "component-store"),
        error_codes=("0x800f081f", "0x80073712"),
        upvotes=25,
        worked_count=21,
        created_at="2026-02-16",
    ),
    FixEntry(
        id="dpc-watchdog-stutter-latencymon",
        title="Trace DPC_WATCHDOG_VIOLATION (0x00000133) and audio/mouse stutter",
        category="Boot & BSOD",
        symptom="Brief 1-second system freezes followed by DPC_WATCHDOG_VIOLATION BSOD.",
        cause="A storage, network, or GPU driver stalls inside a Deferred Procedure Call (DPC) for longer than the kernel timeout.",
        steps=(
            "Update your NVMe/SATA storage controller driver, Wi-Fi/LAN driver, and GPU driver.",
            "Temporarily disable Link State Power Management in Power Options > PCI Express.",
            "Check Reliability Monitor (perfmon /rel) or C:\\Windows\\Minidump with WinDbg to identify the offending .sys driver.",
            "Update motherboard BIOS/firmware for known PCIe/USB stability fixes.",
        ),
        tags=("dpc", "stutter", "bsod", "watchdog"),
        error_codes=("0x00000133", "dpc_watchdog_violation"),
        upvotes=23,
        worked_count=17,
        created_at="2026-02-18",
    ),
    FixEntry(
        id="clock-sync-tls-errors",
        title="Fix ERR_CERT_DATE_INVALID across browsers after CMOS reset",
        category="Network",
        symptom="Every HTTPS site shows NET::ERR_CERT_DATE_INVALID or security warning after power loss.",
        cause="System clock reset to an old year (usually due to a drained CR2032 CMOS battery), making valid TLS certificates appear expired/not-yet-valid.",
        steps=(
            "Open Settings > Time & language > Date & time and click 'Sync now'.",
            "In an elevated terminal, force NTP resync: w32tm /resync /force",
            "If the time resets again every time the PC is unplugged, replace the CR2032 coin-cell battery on the motherboard.",
        ),
        tags=("tls", "ssl", "clock", "cmos", "certificates"),
        error_codes=("err_cert_date_invalid", "err_ssl_protocol_error"),
        upvotes=18,
        worked_count=16,
        created_at="2026-02-20",
    ),
)


def default_db_path() -> Path:
    """Return the writable SQLite path for the local fix library."""
    override = os.environ.get("OPENTRACE_DATA_DIR")
    if override:
        return Path(override) / "fix_library.db"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "OpenTrace" / "fix_library.db"


class FixLibrary:
    """SQLite-backed store for bundled and locally contributed troubleshooting fixes."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fixes (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    symptom TEXT NOT NULL,
                    cause TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    error_codes_json TEXT NOT NULL,
                    author TEXT NOT NULL,
                    source TEXT NOT NULL,
                    upvotes INTEGER NOT NULL DEFAULT 0,
                    worked_count INTEGER NOT NULL DEFAULT 0,
                    user_voted INTEGER NOT NULL DEFAULT 0,
                    user_worked INTEGER NOT NULL DEFAULT 0,
                    verified INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_fixes_category ON fixes (category)")
            for entry in SEED_FIXES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO fixes (
                        id, title, category, symptom, cause,
                        steps_json, tags_json, error_codes_json,
                        author, source, upvotes, worked_count,
                        user_voted, user_worked, verified, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)
                    """,
                    (
                        entry.id,
                        entry.title,
                        entry.category,
                        entry.symptom,
                        entry.cause,
                        json.dumps(list(entry.steps)),
                        json.dumps(list(entry.tags)),
                        json.dumps(list(entry.error_codes)),
                        entry.author,
                        entry.source,
                        entry.upvotes,
                        entry.worked_count,
                        1 if entry.verified else 0,
                        entry.created_at,
                    ),
                )

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> FixEntry:
        return FixEntry(
            id=row["id"],
            title=row["title"],
            category=row["category"],
            symptom=row["symptom"],
            cause=row["cause"],
            steps=tuple(json.loads(row["steps_json"])),
            tags=tuple(json.loads(row["tags_json"])),
            error_codes=tuple(json.loads(row["error_codes_json"])),
            author=row["author"],
            source=row["source"],
            upvotes=int(row["upvotes"]),
            worked_count=int(row["worked_count"]),
            user_voted=bool(row["user_voted"]),
            user_worked=bool(row["user_worked"]),
            verified=bool(row["verified"]),
            created_at=row["created_at"],
        )

    def search(self, query: str = "", category: str = "All") -> list[FixEntry]:
        """Search fixes by text/error-code and category, sorted by relevance and helpfulness."""
        clauses: list[str] = []
        params: list[str] = []
        if category == "My Fixes":
            clauses.append("source = 'local'")
        elif category and category != "All":
            clauses.append("category = ?")
            params.append(category)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(f"SELECT * FROM fixes {where}", params).fetchall()

        entries = [self._row_to_entry(row) for row in rows]
        tokens = [tok for tok in re.split(r"\s+", (query or "").strip().lower()) if tok]
        if not tokens:
            entries.sort(key=lambda e: (e.worked_count + e.upvotes, e.title.lower()), reverse=True)
            return entries

        scored: list[tuple[float, FixEntry]] = []
        for entry in entries:
            codes_blob = " ".join(entry.error_codes).lower()
            tags_blob = " ".join(entry.tags).lower()
            title_low = entry.title.lower()
            full_blob = " ".join(
                (
                    title_low,
                    entry.symptom.lower(),
                    entry.cause.lower(),
                    tags_blob,
                    codes_blob,
                    " ".join(entry.steps).lower(),
                )
            )
            if not all(tok in full_blob for tok in tokens):
                continue

            score = 0.0
            for tok in tokens:
                if tok in codes_blob:
                    score += 30
                if tok in title_low:
                    score += 15
                if tok in tags_blob:
                    score += 10
            score += min(20.0, (entry.worked_count + entry.upvotes) * 0.2)
            scored.append((score, entry))

        scored.sort(key=lambda pair: (pair[0], pair[1].worked_count), reverse=True)
        return [entry for _, entry in scored]

    def get(self, fix_id: str) -> FixEntry | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM fixes WHERE id = ?", (fix_id,)).fetchone()
        return self._row_to_entry(row) if row is not None else None

    def add_fix(
        self,
        *,
        title: str,
        category: str,
        symptom: str,
        cause: str,
        steps: list[str] | tuple[str, ...],
        tags: list[str] | tuple[str, ...] = (),
        error_codes: list[str] | tuple[str, ...] = (),
        author: str = "Local contributor",
    ) -> FixEntry:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Fix title cannot be empty")
        clean_steps = tuple(step.strip() for step in steps if step.strip())
        if not clean_steps:
            raise ValueError("At least one fix step is required")

        clean_tags = tuple(t.strip().lower() for t in tags if t.strip())
        clean_codes = tuple(c.strip().lower() for c in error_codes if c.strip())
        slug = re.sub(r"[^a-z0-9]+", "-", clean_title.lower()).strip("-")[:36] or "custom-fix"
        suffix = hashlib.sha1(
            f"{clean_title}:{datetime.now(timezone.utc).isoformat()}".encode()
        ).hexdigest()[:6]
        fix_id = f"{slug}-{suffix}"
        created_at = datetime.now().strftime("%Y-%m-%d")

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO fixes (
                    id, title, category, symptom, cause,
                    steps_json, tags_json, error_codes_json,
                    author, source, upvotes, worked_count,
                    user_voted, user_worked, verified, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'local', 1, 1, 1, 1, 0, ?)
                """,
                (
                    fix_id,
                    clean_title,
                    category.strip() or "Apps & Runtimes",
                    symptom.strip() or clean_title,
                    cause.strip() or "User-documented root cause",
                    json.dumps(list(clean_steps)),
                    json.dumps(list(clean_tags)),
                    json.dumps(list(clean_codes)),
                    author.strip() or "Local contributor",
                    created_at,
                ),
            )
        created = self.get(fix_id)
        assert created is not None
        return created

    def toggle_upvote(self, fix_id: str) -> FixEntry | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT upvotes, user_voted FROM fixes WHERE id = ?", (fix_id,)
            ).fetchone()
            if row is None:
                return None
            new_voted = 0 if row["user_voted"] else 1
            new_upvotes = max(0, int(row["upvotes"]) + (1 if new_voted else -1))
            conn.execute(
                "UPDATE fixes SET upvotes = ?, user_voted = ? WHERE id = ?",
                (new_upvotes, new_voted, fix_id),
            )
        return self.get(fix_id)

    def toggle_worked(self, fix_id: str) -> FixEntry | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT worked_count, user_worked FROM fixes WHERE id = ?", (fix_id,)
            ).fetchone()
            if row is None:
                return None
            new_worked = 0 if row["user_worked"] else 1
            new_count = max(0, int(row["worked_count"]) + (1 if new_worked else -1))
            conn.execute(
                "UPDATE fixes SET worked_count = ?, user_worked = ? WHERE id = ?",
                (new_count, new_worked, fix_id),
            )
        return self.get(fix_id)

    def delete_local_fix(self, fix_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM fixes WHERE id = ? AND source = 'local'",
                (fix_id,),
            )
            return cursor.rowcount > 0

    def stats(self) -> tuple[int, int, int]:
        """Return (total_fixes, local_fixes, total_worked_confirmations)."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN source = 'local' THEN 1 ELSE 0 END) AS local_count,
                    COALESCE(SUM(worked_count), 0) AS worked_sum
                FROM fixes
                """
            ).fetchone()
        return int(row["total"] or 0), int(row["local_count"] or 0), int(row["worked_sum"] or 0)


def format_pr_markdown(entry: FixEntry) -> str:
    """Format a FixEntry as Markdown for a community GitHub issue or pull request."""
    codes = ", ".join(f"`{code}`" for code in entry.error_codes) or "None"
    tags = ", ".join(entry.tags) or "none"
    lines = [
        f"### {entry.title}",
        "",
        f"- **Category:** {entry.category}",
        f"- **Error codes:** {codes}",
        f"- **Tags:** {tags}",
        "",
        f"**Symptom:** {entry.symptom}",
        "",
        f"**Root cause:** {entry.cause}",
        "",
        "**Steps:**",
    ]
    for index, step in enumerate(entry.steps, start=1):
        lines.append(f"{index}. {step}")
    return "\n".join(lines)
