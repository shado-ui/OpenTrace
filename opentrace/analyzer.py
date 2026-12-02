"""Rule-based error analysis.

The knowledge base is intentionally small but practical: it covers the stop
codes and messages people hit most often on Windows. Everything is matched
locally with regular expressions — no network calls, no telemetry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class KnowledgeEntry:
    id: str
    title: str
    patterns: tuple[str, ...]
    severity: str
    summary: str
    causes: tuple[str, ...]
    fixes: tuple[str, ...]


@dataclass(frozen=True)
class AnalysisResult:
    query: str
    entry: KnowledgeEntry | None
    codes: tuple[str, ...] = field(default_factory=tuple)
    confidence: str = "Low"

    @property
    def matched(self) -> bool:
        return self.entry is not None


KNOWLEDGE: tuple[KnowledgeEntry, ...] = (
    KnowledgeEntry(
        id="access_violation",
        title="Access violation (0xc0000005)",
        patterns=(r"0x0*c0000005", r"access[_ ]violation", r"exception_access_violation"),
        severity="critical",
        summary=(
            "A program tried to read or write memory it does not own. Windows stopped "
            "it to protect the rest of the system. The fault is usually a driver, bad "
            "RAM, or a damaged installation rather than the application itself."
        ),
        causes=(
            "An outdated, damaged, or incompatible GPU or chipset driver",
            "Faulty RAM, especially with XMP/EXPO or a manual overclock",
            "Corrupted Windows system files or a broken Visual C++ runtime",
            "Antivirus hooks or unstable CPU/GPU overclocks",
        ),
        fixes=(
            (
                "Run the Windows Memory Diagnostic: press Win+R, type mdsched.exe, then choose "
                '"Restart now and check for problems". Repeat with one RAM stick at a time if it reports errors.'
            ),
            (
                "Open an elevated terminal and run sfc /scannow, followed by "
                "DISM /Online /Cleanup-Image /RestoreHealth."
            ),
            (
                "Clean-install the GPU driver with DDU in Safe Mode, then install the latest "
                "driver from NVIDIA, AMD, or Intel."
            ),
            "Disable XMP/EXPO and any overclock in BIOS, then retest. Re-enable one change at a time.",
            "If a single app keeps crashing, reinstall it and its Visual C++ Redistributable.",
        ),
    ),
    KnowledgeEntry(
        id="irql_not_less_or_equal",
        title="IRQL_NOT_LESS_OR_EQUAL (0x0000000A)",
        patterns=(r"irql_not_less_or_equal", r"0x0*0000000a"),
        severity="critical",
        summary=(
            "A kernel-mode driver accessed memory at an invalid interrupt level. Windows "
            "could not safely continue, so it stopped with a blue screen. Drivers and "
            "faulty RAM are the two most common triggers."
        ),
        causes=(
            "A recently updated or incompatible driver (often GPU, network, or Wi-Fi)",
            "Failing RAM or an unstable memory overclock",
            "Third-party antivirus or firewall filter drivers",
            "A Windows update that conflicts with an existing driver",
        ),
        fixes=(
            (
                "Check Reliability Monitor (Win+R, type perfmon /rel) for the faulting driver, "
                "then roll it back or update it."
            ),
            "If the crashes began after an update, uninstall that update from Windows Update history.",
            "Run sfc /scannow and DISM /Online /Cleanup-Image /RestoreHealth in an elevated terminal.",
            "Run mdsched.exe and test RAM sticks individually if errors appear.",
            "Temporarily remove third-party antivirus to rule out a filter driver conflict.",
        ),
    ),
    KnowledgeEntry(
        id="page_fault_in_nonpaged_area",
        title="PAGE_FAULT_IN_NONPAGED_AREA (0x00000050)",
        patterns=(r"page_fault_in_nonpaged_area", r"0x0*00000050"),
        severity="critical",
        summary=(
            "Windows asked for memory that was not resident and could not be loaded. "
            "This points at defective RAM, a corrupt page file, or a driver touching "
            "memory it should not."
        ),
        causes=(
            "Faulty RAM or an unstable overclock",
            "A corrupted page file or failing system drive",
            "An incompatible driver or antivirus component",
            "Disk errors that prevent memory-mapped files from loading",
        ),
        fixes=(
            "Run mdsched.exe, then test each RAM stick separately if errors are found.",
            "Check the drive: chkdsk C: /f /r from an elevated terminal (schedule it for reboot).",
            "Run sfc /scannow and DISM /Online /Cleanup-Image /RestoreHealth.",
            "Reset the page file to system-managed under System Properties > Advanced > Performance.",
            "Update or roll back the most recently changed driver.",
        ),
    ),
    KnowledgeEntry(
        id="critical_process_died",
        title="CRITICAL_PROCESS_DIED (0x000000EF)",
        patterns=(r"critical_process_died", r"0x0*000000ef"),
        severity="critical",
        summary=(
            "A process Windows cannot run without, such as winlogon or csrss, stopped "
            "unexpectedly. The system cannot recover from this, so it restarts. Corrupt "
            "system files and storage problems are common causes."
        ),
        causes=(
            "Corrupted Windows system files or a failed update",
            "A failing system drive or bad sectors",
            "A driver or antivirus component terminating a critical process",
            "Severe malware activity",
        ),
        fixes=(
            "Boot into Safe Mode and run sfc /scannow plus DISM /Online /Cleanup-Image /RestoreHealth.",
            "Run chkdsk C: /f /r and check the drive's SMART health with CrystalDiskInfo.",
            "Run a full offline scan with Microsoft Defender.",
            "Uninstall the latest update or driver if the crashes started right after it.",
            "As a last resort, use System Restore or reset Windows while keeping files.",
        ),
    ),
    KnowledgeEntry(
        id="whea_uncorrectable_error",
        title="WHEA_UNCORRECTABLE_ERROR (0x00000124)",
        patterns=(r"whea_uncorrectable_error", r"0x0*00000124"),
        severity="critical",
        summary=(
            "The hardware reported an unrecoverable error. This is almost always physical: "
            "unstable power, overheating, failing RAM, or a CPU/PCIe fault. Software fixes "
            "rarely help on their own."
        ),
        causes=(
            "Overheating CPU, GPU, or VRM",
            "An unstable overclock or undervolt",
            "A failing power supply or loose power connectors",
            "Defective RAM, CPU, or motherboard",
        ),
        fixes=(
            "Remove all overclocks and undervolts, including XMP/EXPO, and retest.",
            "Monitor temperatures under load (HWiNFO64); clean dust and reseat the cooler if needed.",
            "Reseat RAM, GPU, and power cables; test with one RAM stick at a time.",
            "Check that the PSU has enough headroom for the GPU's transient spikes.",
            "If it persists at stock settings, test components in another system or with a repair shop.",
        ),
    ),
    KnowledgeEntry(
        id="dpc_watchdog_violation",
        title="DPC_WATCHDOG_VIOLATION (0x00000133)",
        patterns=(r"dpc_watchdog_violation", r"0x0*00000133"),
        severity="critical",
        summary=(
            "A deferred procedure call or interrupt ran longer than the watchdog allows. "
            "The usual culprit is a storage, GPU, or network driver — sometimes failing "
            "SSD firmware or a loose SATA/NVMe connection."
        ),
        causes=(
            "An outdated SATA/NVMe, GPU, or network driver",
            "SSD firmware bugs or a drive that is dropping off the bus",
            "A failing drive or loose cable",
            "Aggressive power-saving settings putting devices to sleep mid-operation",
        ),
        fixes=(
            "Update the motherboard chipset, storage, and GPU drivers from the vendor.",
            "Check the SSD firmware with the manufacturer's tool (Samsung Magician, WD Dashboard, etc.).",
            "Reseat NVMe/SATA drives and cables; run chkdsk and check SMART health.",
            "Set the Windows power plan to Balanced or High performance and disable PCIe link state power management.",
            "Disconnect USB hubs and extra peripherals to isolate a misbehaving device.",
        ),
    ),
    KnowledgeEntry(
        id="kernel_security_check_failure",
        title="KERNEL_SECURITY_CHECK_FAILURE (0x00000139)",
        patterns=(r"kernel_security_check_failure", r"0x0*00000139"),
        severity="critical",
        summary=(
            "A kernel structure was corrupted and a built-in security check caught it. "
            "This is a symptom rather than a root cause: bad RAM, a rogue driver, or "
            "corrupted system files can all produce it."
        ),
        causes=(
            "Faulty RAM or an unstable memory overclock",
            "A driver writing to memory it does not own",
            "Corrupted Windows system files",
            "Malware or a badly behaved antivirus",
        ),
        fixes=(
            "Run mdsched.exe and remove any memory overclock.",
            "Run sfc /scannow and DISM /Online /Cleanup-Image /RestoreHealth.",
            "Update or roll back recently installed drivers, especially GPU and network.",
            "Run a full Defender offline scan.",
            "Check Reliability Monitor for the module named in the crash details.",
        ),
    ),
    KnowledgeEntry(
        id="system_thread_exception",
        title="SYSTEM_THREAD_EXCEPTION_NOT_HANDLED (0x0000007E)",
        patterns=(r"system_thread_exception_not_handled", r"0x0*0000007e", r"0x0*1000007e"),
        severity="critical",
        summary=(
            "A system thread raised an exception that no handler caught. The stop code "
            "often names the offending driver, which makes this one of the easier blue "
            "screens to trace."
        ),
        causes=(
            "An incompatible or corrupted driver",
            "Faulty RAM",
            "Corrupted system files after an update",
            "Antivirus or virtualization software hooking the kernel",
        ),
        fixes=(
            "Note the .sys file named on the blue screen and search for its vendor; update or remove that driver.",
            "Run sfc /scannow and DISM /Online /Cleanup-Image /RestoreHealth.",
            "Boot into Safe Mode and uninstall the most recent driver or update.",
            "Run mdsched.exe to rule out RAM.",
            "Update the BIOS/UEFI if the vendor lists stability fixes for your board.",
        ),
    ),
    KnowledgeEntry(
        id="kernel_data_inpage_error",
        title="KERNEL_DATA_INPAGE_ERROR (0x0000007A)",
        patterns=(r"kernel_data_inpage_error", r"0x0*0000007a"),
        severity="critical",
        summary=(
            "Windows could not read a page of kernel data from the page file or disk. "
            "This usually means the storage device or its connection is failing, or the "
            "file system is damaged."
        ),
        causes=(
            "A failing hard drive or SSD",
            "Bad sectors or a corrupted file system",
            "A loose or failing SATA/NVMe cable",
            "Faulty RAM causing page file corruption",
        ),
        fixes=(
            "Run chkdsk C: /f /r from an elevated terminal and let it complete at reboot.",
            "Check drive health with CrystalDiskInfo or the manufacturer's tool; back up immediately if SMART is warning.",
            "Reseat the drive and its cables, or try another SATA port.",
            "Run mdsched.exe to test RAM.",
            "Replace the drive if errors continue — do not keep important data on it.",
        ),
    ),
    KnowledgeEntry(
        id="inaccessible_boot_device",
        title="INACCESSIBLE_BOOT_DEVICE (0x0000007B)",
        patterns=(r"inaccessible_boot_device", r"0x0*0000007b"),
        severity="critical",
        summary=(
            "Windows lost access to the drive it booted from. This often happens after "
            "a storage mode change in BIOS (AHCI/RAID), a clone to new hardware, or a "
            "failing drive."
        ),
        causes=(
            "SATA/NVMe controller mode changed in BIOS",
            "A missing or incompatible storage driver",
            "A failing drive or loose connection",
            "An interrupted update or a bad disk clone",
        ),
        fixes=(
            "Enter BIOS and set the SATA mode back to what it was before (usually AHCI), then boot again.",
            "Use Windows Startup Repair from the installation media.",
            "From WinRE, run chkdsk C: /f and bootrec /rebuildbcd.",
            "If you cloned the drive, verify the clone is complete and the boot mode (UEFI/legacy) matches.",
            "Check the drive in another system if Windows still cannot see it.",
        ),
    ),
    KnowledgeEntry(
        id="memory_management",
        title="MEMORY_MANAGEMENT (0x0000001A)",
        patterns=(r"memory_management", r"0x0*0000001a"),
        severity="critical",
        summary=(
            "Windows detected a fatal inconsistency in its memory management structures. "
            "In practice this is a RAM problem, a driver corrupting memory, or a failing "
            "storage device backing the page file."
        ),
        causes=(
            "Defective or mismatched RAM",
            "An unstable memory overclock (XMP/EXPO)",
            "A driver or antivirus writing where it should not",
            "Disk or page file corruption",
        ),
        fixes=(
            "Run mdsched.exe; if it reports errors, test sticks individually and replace the faulty one.",
            "Disable XMP/EXPO and any manual memory tuning.",
            "Run sfc /scannow and DISM /Online /Cleanup-Image /RestoreHealth.",
            "Run chkdsk C: /f /r to rule out page file corruption.",
            "Update the BIOS and chipset driver for better memory compatibility.",
        ),
    ),
    KnowledgeEntry(
        id="video_tdr_failure",
        title="VIDEO_TDR_FAILURE (0x00000116)",
        patterns=(
            r"video_tdr_failure",
            r"0x0*00000116",
            r"display driver stopped responding",
            r"display driver .* has stopped responding",
        ),
        severity="warning",
        summary=(
            "The graphics driver stopped responding and Windows reset it (Timeout Detection "
            "and Recovery). One-off events are usually harmless; repeated ones point at the "
            "GPU, its driver, or power delivery."
        ),
        causes=(
            "An unstable GPU overclock or undervolt",
            "A corrupted or outdated graphics driver",
            "Overheating or insufficient power delivery",
            "A failing GPU or VRAM",
        ),
        fixes=(
            "Remove GPU overclocks/undervolts and retest.",
            "Clean-install the driver with DDU, then install the latest stable version.",
            "Monitor GPU temperatures and hotspot temperature under load.",
            "Check that both PCIe power cables are seated and the PSU is adequate.",
            "If it happens at stock settings in several apps, test the GPU in another system.",
        ),
    ),
    KnowledgeEntry(
        id="dll_init_failed",
        title="Application failed to initialize (0xc0000142)",
        patterns=(r"0x0*c0000142", r"dll initialization failed"),
        severity="warning",
        summary=(
            "A DLL required by the application failed to initialize. This is common with "
            "broken Visual C++ runtimes, missing dependencies, or a program installed in a "
            "path it cannot access."
        ),
        causes=(
            "A missing or mismatched Visual C++ Redistributable",
            "Corrupted application files",
            "A compatibility or permissions problem",
            "Antivirus blocking a DLL",
        ),
        fixes=(
            "Install the latest Visual C++ Redistributable (both x64 and x86) from Microsoft.",
            "Reinstall the affected application.",
            (
                "Right-click the app > Properties > Compatibility and try running it as administrator "
                "or with compatibility mode for an older Windows version."
            ),
            "Temporarily disable antivirus to see if it is blocking the DLL.",
            "Run sfc /scannow if multiple apps fail with the same code.",
        ),
    ),
    KnowledgeEntry(
        id="invalid_image_format",
        title="Invalid image format (0xc000007b)",
        patterns=(r"0x0*c000007b", r"unable to start correctly"),
        severity="warning",
        summary=(
            "The application tried to load a DLL built for the wrong architecture, or the "
            "DLL is corrupted. A 64-bit app loading a 32-bit DLL (or vice versa) produces "
            "exactly this code."
        ),
        causes=(
            "Missing or mismatched Visual C++ Redistributable (x86 vs x64)",
            "A corrupted DirectX or .NET installation",
            "A 32/64-bit mismatch in the app's folder",
            "A damaged system DLL",
        ),
        fixes=(
            "Install both the x86 and x64 Visual C++ Redistributable packages, then reboot.",
            "Run the DirectX End-User Runtime web installer to restore d3dx DLLs.",
            "Reinstall the application, making sure you downloaded the correct 32/64-bit build.",
            "Run sfc /scannow and DISM /Online /Cleanup-Image /RestoreHealth.",
            "Avoid copying DLLs from random download sites — use official installers.",
        ),
    ),
    KnowledgeEntry(
        id="winlogon_failure",
        title="WINLOGON fatal error (0xc000021a)",
        patterns=(r"0x0*c000021a",),
        severity="critical",
        summary=(
            "A user-mode critical process (winlogon or csrss) failed, so Windows cannot "
            "keep the session alive. Updates, third-party security software, and corrupted "
            "system files are typical causes."
        ),
        causes=(
            "A failed or interrupted Windows update",
            "A corrupted system file",
            "Third-party security software replacing system components",
            "A damaged user profile or driver",
        ),
        fixes=(
            "Use Startup Repair from Windows recovery media.",
            "From WinRE, run sfc /scannow /offbootdir=C:\\ /offwindir=C:\\Windows.",
            "Uninstall recently installed updates or security software.",
            "Use System Restore to return to a point before the failure.",
            "If nothing works, reset Windows while keeping personal files.",
        ),
    ),
    KnowledgeEntry(
        id="boot_config_error",
        title="Boot configuration error (0xc000000f / 0xc0000225)",
        patterns=(
            r"0x0*c000000f",
            r"0x0*c0000098",
            r"0x0*c0000225",
            r"bootmgr is missing",
            r"boot configuration data",
        ),
        severity="critical",
        summary=(
            "Windows cannot read the Boot Configuration Data (BCD) or find the boot device. "
            "This usually follows a failed update, a disk change, or a corrupted boot "
            "partition — the files on the drive are often still intact."
        ),
        causes=(
            "Corrupted BCD store",
            "A disconnected or failing boot drive",
            "A changed boot order or UEFI/legacy mode",
            "An interrupted Windows update",
        ),
        fixes=(
            "Boot from Windows installation media and choose Repair your computer > Startup Repair.",
            "In WinRE, open Command Prompt and run: bootrec /fixmbr, bootrec /fixboot, bootrec /rebuildbcd.",
            "Check BIOS boot order and make sure the Windows drive is first.",
            "Verify the drive is detected in BIOS; reseat it if not.",
            "If the BCD is rebuilt but Windows still fails, run chkdsk C: /f /r.",
        ),
    ),
    KnowledgeEntry(
        id="access_denied",
        title="Access is denied (0x80070005)",
        patterns=(r"0x80070005", r"access is denied"),
        severity="warning",
        summary=(
            "Windows refused an operation because the account or process lacks permission. "
            "It is common during Windows Update, app installs, and file operations, and is "
            "usually a permissions or security-software issue rather than corruption."
        ),
        causes=(
            "The app is not running with sufficient privileges",
            "File or registry permissions were changed",
            "Antivirus or ransomware protection blocked the action",
            "A corrupted Windows Update component",
        ),
        fixes=(
            "Run the installer or app as administrator.",
            "Check the file/folder's Security tab and grant your account Full control if appropriate.",
            "Temporarily pause third-party antivirus or Controlled Folder Access and retry.",
            "Reset Windows Update components if the error appears while updating.",
            "Create a new local administrator account to rule out a damaged profile.",
        ),
    ),
    KnowledgeEntry(
        id="unspecified_error",
        title="Unspecified error (0x80004005)",
        patterns=(r"0x80004005",),
        severity="warning",
        summary=(
            "A generic COM/Windows error with no specific meaning of its own. The context "
            "matters: it appears in Windows Update, file sharing, Outlook, and virtual "
            "machine tools, so treat it as a symptom and inspect the surrounding message."
        ),
        causes=(
            "A failed Windows Update component",
            "Network sharing or credential problems",
            "A broken COM registration",
            "Permissions or third-party software interference",
        ),
        fixes=(
            "Note which app or feature produced the error and address that component specifically.",
            "Run the Windows Update troubleshooter if it happened during an update.",
            "Re-register the relevant DLLs or repair the affected application.",
            "Check Event Viewer for a more specific error at the same timestamp.",
            "Run sfc /scannow to rule out damaged system files.",
        ),
    ),
    KnowledgeEntry(
        id="dotnet_source_missing",
        title=".NET source files missing (0x800f081f)",
        patterns=(r"0x800f081f",),
        severity="warning",
        summary=(
            "Windows could not find the source files needed to install or repair .NET "
            "Framework 3.5 (or another optional component). The payload is not on the "
            "machine and Windows Update could not supply it."
        ),
        causes=(
            "The optional feature payload is missing from the local image",
            "Windows Update is blocked or misconfigured",
            "A corporate WSUS policy that does not carry the payload",
        ),
        fixes=(
            (
                "Mount a Windows ISO matching your build and run: DISM /Online /Enable-Feature "
                "/FeatureName:NetFx3 /All /Source:D:\\sources\\sxs /LimitAccess (adjust the drive letter)."
            ),
            "Temporarily allow Windows Update to download optional features, then retry.",
            "If managed by IT, ask for the .NET 3.5 payload or a WSUS approval.",
            "Run sfc /scannow and DISM /Online /Cleanup-Image /RestoreHealth first.",
        ),
    ),
    KnowledgeEntry(
        id="component_store_corrupt",
        title="Component store corruption (0x80073712 / 0x800f0922)",
        patterns=(r"0x80073712", r"0x800f0922", r"component store", r"0x800f0988"),
        severity="warning",
        summary=(
            "Windows Update failed because the component store (WinSxS) is damaged or an "
            "update could not complete. Repairing the store usually clears it."
        ),
        causes=(
            "Corrupted WinSxS component store",
            "An interrupted update",
            "Insufficient free space on the system drive",
            "A third-party update blocker",
        ),
        fixes=(
            "Run DISM /Online /Cleanup-Image /RestoreHealth in an elevated terminal.",
            "Follow with sfc /scannow and reboot.",
            "Free at least 15-20 GB on the Windows drive.",
            "Run the Windows Update troubleshooter, then retry the update.",
            (
                "If it still fails, reset Windows Update components (stop wuauserv, cryptSvc, bits, msiserver; "
                "rename SoftwareDistribution and catroot2; restart services)."
            ),
        ),
    ),
    KnowledgeEntry(
        id="windows_update_network",
        title="Windows Update cannot reach the service (0x8024402c / 0x80072ee7)",
        patterns=(
            r"0x8024402c",
            r"0x80240034",
            r"0x80072ee7",
            r"0x80072efd",
            r"0x80072efe",
            r"windows update.*(connect|reach)",
        ),
        severity="warning",
        summary=(
            "Windows Update could not resolve or reach Microsoft's servers. This is a "
            "network, DNS, proxy, or firewall problem, not a damaged Windows installation."
        ),
        causes=(
            "DNS resolution failure or an unreachable update endpoint",
            "A proxy, VPN, or firewall blocking Windows Update",
            "A misconfigured or metered connection",
            "A stale Windows Update cache",
        ),
        fixes=(
            "Confirm other HTTPS sites load; if not, fix DNS first (try 1.1.1.1 or 8.8.8.8).",
            "Disconnect VPN/proxy and retry; check Windows Update's proxy settings if you need them.",
            "Run the Windows Update troubleshooter.",
            "Reset the update cache: stop wuauserv and bits, rename C:\\Windows\\SoftwareDistribution, restart both services.",
            "Check that the date and time are correct — certificate validation fails otherwise.",
        ),
    ),
    KnowledgeEntry(
        id="dns_resolution",
        title="DNS name resolution failure",
        patterns=(
            r"dns_probe_finished_nxdomain",
            r"dns_probe_finished_no_internet",
            r"err_name_not_resolved",
            r"dns server",
            r"could not resolve",
            r"name or service not known",
        ),
        severity="warning",
        summary=(
            "The device can reach the network but not translate a domain name into an IP "
            "address. The problem is almost always DNS configuration, a stale cache, or "
            "the DNS server itself — not the website."
        ),
        causes=(
            "The router or ISP DNS server is unreachable",
            "A stale or poisoned local DNS cache",
            "A VPN or proxy changing DNS settings",
            "A typo in the hostname or a domain that no longer exists",
        ),
        fixes=(
            "Flush the cache: ipconfig /flushdns in an elevated terminal, then retry.",
            "Set DNS to 1.1.1.1 and 8.8.8.8 on the active adapter, then run ipconfig /renew.",
            "Disconnect VPN/proxy software and retry.",
            "Test with nslookup example.com 1.1.1.1; if that works, your configured DNS is the problem.",
            "Restart the router if every device on the network is affected.",
        ),
    ),
    KnowledgeEntry(
        id="connection_failed",
        title="Connection timeout or refusal",
        patterns=(
            r"err_connection_timed_out",
            r"err_connection_refused",
            r"err_internet_disconnected",
            r"err_connection_reset",
            r"err_network_changed",
            r"connection timed out",
            r"connection refused",
        ),
        severity="warning",
        summary=(
            "The browser reached DNS but could not open a connection. A refusal usually "
            "means nothing is listening on the port; a timeout usually means a firewall, "
            "route, or the remote service is down."
        ),
        causes=(
            "The service or port is down or blocked",
            "A local firewall, VPN, or proxy intercepting traffic",
            "A broken Wi-Fi/Ethernet connection or driver",
            "The site blocks your region or network",
        ),
        fixes=(
            "Try another device on the same network to see whether the problem is local.",
            "Disable VPN/proxy and retry; check the browser's proxy settings.",
            "Run ping 1.1.1.1 and ping example.com to separate routing from DNS.",
            "Restart the network adapter or run ipconfig /release, ipconfig /renew, ipconfig /flushdns.",
            "If only one site fails, the remote service is likely down — check its status page.",
        ),
    ),
    KnowledgeEntry(
        id="missing_runtime",
        title="Missing runtime DLL",
        patterns=(
            r"api-ms-win-crt",
            r"vcruntime140",
            r"msvcp140",
            r"d3dx9_\d+",
            r"xinput1_3",
            r"code execution cannot proceed",
            r"\.dll (was not found|is missing)",
        ),
        severity="warning",
        summary=(
            "The application needs a runtime library that is not installed or is the wrong "
            "version. This is a dependency problem, not a Windows failure — installing the "
            "correct runtime package fixes it."
        ),
        causes=(
            "Visual C++ Redistributable is missing or outdated",
            "DirectX 9 components are not installed (common with older games)",
            "A 32/64-bit mismatch",
            "The app was copied from another PC without its dependencies",
        ),
        fixes=(
            "Install the latest Visual C++ Redistributable for both x64 and x86 from Microsoft.",
            "For d3dx9/xinput errors, install the DirectX End-User Runtime.",
            "Reinstall the application using its official installer.",
            "Install the .NET Desktop Runtime if the app targets .NET.",
            "Do not download individual DLLs from third-party sites.",
        ),
    ),
    KnowledgeEntry(
        id="file_corrupt",
        title="File or directory is corrupted (0x80070570)",
        patterns=(r"0x80070570", r"file or directory is corrupted"),
        severity="warning",
        summary=(
            "Windows found inconsistent file system metadata. This can be a one-off result "
            "of an unsafe shutdown, but repeated occurrences suggest a failing drive or RAM."
        ),
        causes=(
            "An interrupted write or unsafe shutdown",
            "A failing drive or bad sectors",
            "Faulty RAM corrupting data",
            "A loose SATA/NVMe connection",
        ),
        fixes=(
            "Run chkdsk C: /f /r from an elevated terminal.",
            "Check SMART health and back up important files first if the drive is suspect.",
            "Reseat the drive and cables.",
            "Run mdsched.exe to rule out RAM.",
            "Reinstall or repair the app whose files were corrupted.",
        ),
    ),
    KnowledgeEntry(
        id="out_of_memory",
        title="Not enough memory (0x8007000E)",
        patterns=(r"0x8007000e", r"out of memory", r"not enough memory"),
        severity="warning",
        summary=(
            "An application asked for more memory than Windows could provide. This can be "
            "normal for very large workloads, or a sign of a memory leak, a too-small page "
            "file, or a 32-bit app hitting its address-space limit."
        ),
        causes=(
            "Too many apps competing for RAM",
            "A memory leak in the application",
            "The page file is disabled or too small",
            "A 32-bit app exhausting its 2-4 GB address space",
        ),
        fixes=(
            "Close unused apps and check Task Manager for the biggest memory consumers.",
            "Let Windows manage the page file (System Properties > Advanced > Performance > Advanced).",
            "Update the application — leaks are usually fixed by the vendor.",
            "If it is a 32-bit app, check for a 64-bit build.",
            "Add RAM if the workload consistently exceeds physical memory.",
        ),
    ),
    KnowledgeEntry(
        id="system_file_missing",
        title="The system cannot find the file specified (0x80070002)",
        patterns=(r"0x80070002", r"system cannot find the file specified"),
        severity="warning",
        summary=(
            "A required file or registry entry is missing. It often appears during Windows "
            "Update or when a shortcut/service points at a file that was moved or deleted."
        ),
        causes=(
            "A deleted or moved application file",
            "A stale Windows Update cache",
            "A broken service or startup entry",
            "Corrupted system files",
        ),
        fixes=(
            "Identify which app or service reports the error and repair/reinstall it.",
            "Reset the Windows Update cache if it happens while updating.",
            "Run sfc /scannow and DISM /Online /Cleanup-Image /RestoreHealth.",
            "Check Autoruns for startup entries pointing at missing files.",
            "Restore the file from backup or System Restore if you know what was removed.",
        ),
    ),
    KnowledgeEntry(
        id="driver_power_state_failure",
        title="DRIVER_POWER_STATE_FAILURE (0x0000009F)",
        patterns=(r"driver_power_state_failure", r"0x0*0000009f"),
        severity="warning",
        summary=(
            "A driver did not complete a power state transition, typically while sleeping "
            "or waking. USB devices, network adapters, and GPU drivers are frequent "
            "offenders."
        ),
        causes=(
            "A driver that does not handle sleep/wake correctly",
            "USB or Bluetooth devices waking the system",
            "Fast Startup conflicts",
            "Outdated chipset or network drivers",
        ),
        fixes=(
            "Update the chipset, network, GPU, and USB drivers.",
            "Disable Fast Startup (Control Panel > Power Options > Choose what the power buttons do).",
            "Disconnect USB devices one at a time to find the trigger.",
            "In Device Manager, review power management settings for network/USB adapters.",
            "Run powercfg /energy and powercfg /lastwake to see what woke the system.",
        ),
    ),
    KnowledgeEntry(
        id="bad_pool_header",
        title="BAD_POOL_HEADER / pool corruption (0x00000019)",
        patterns=(r"bad_pool_header", r"0x0*00000019", r"0x0*000000c2"),
        severity="critical",
        summary=(
            "The kernel's memory pool metadata was corrupted. A driver wrote past the end "
            "of an allocation, or the RAM itself is faulty."
        ),
        causes=(
            "A buggy or incompatible driver",
            "Faulty RAM",
            "Antivirus or disk-encryption filter drivers",
            "A corrupted Windows installation",
        ),
        fixes=(
            "Check Reliability Monitor and Event Viewer for the driver named around the crash.",
            "Update or remove recently installed drivers and filter software.",
            "Run mdsched.exe and disable memory overclocks.",
            "Run sfc /scannow and DISM /Online /Cleanup-Image /RestoreHealth.",
            "Use Driver Verifier (carefully) to identify the offending driver.",
        ),
    ),
    KnowledgeEntry(
        id="unexpected_kernel_mode_trap",
        title="UNEXPECTED_KERNEL_MODE_TRAP (0x0000007F)",
        patterns=(r"unexpected_kernel_mode_trap", r"0x0*0000007f"),
        severity="critical",
        summary=(
            "The processor raised a trap the kernel did not expect — often a double fault "
            "caused by bad RAM, an unstable overclock, or a driver making an invalid call."
        ),
        causes=(
            "Faulty RAM or an unstable CPU/memory overclock",
            "An incompatible driver",
            "Overheating or insufficient power",
            "A hardware fault on the motherboard or CPU",
        ),
        fixes=(
            "Reset BIOS to defaults, disable XMP/EXPO, and retest.",
            "Run mdsched.exe and test RAM sticks individually.",
            "Update chipset and device drivers.",
            "Monitor temperatures and check PSU health.",
            "If it persists at stock settings, test the CPU/motherboard with a repair shop.",
        ),
    ),
    KnowledgeEntry(
        id="dxgkrnl_fatal_error",
        title="VIDEO_DXGKRNL_FATAL_ERROR (0x00000113)",
        patterns=(r"video_dxgkrnl_fatal_error", r"0x0*00000113"),
        severity="critical",
        summary=(
            "The DirectX graphics kernel subsystem detected a fatal violation, most commonly on "
            "hybrid-graphics laptops switching between integrated and discrete GPUs."
        ),
        causes=(
            "Corrupted or mismatched NVIDIA/AMD and Intel/AMD integrated GPU drivers",
            "GPU power-state transition failure during sleep or Optimus/MUX switching",
            "Overheating or unstable GPU overclock",
        ),
        fixes=(
            "Clean-install BOTH the integrated (Intel/AMD) and discrete (NVIDIA/AMD) GPU drivers with DDU.",
            "Update your laptop BIOS/firmware and chipset drivers from the OEM support page.",
            "Remove MSI Afterburner or GPU undervolts/overclocks temporarily to test stability.",
            "Disable Fast Startup in Control Panel > Power Options.",
        ),
    ),
    KnowledgeEntry(
        id="bad_system_config_info",
        title="BAD_SYSTEM_CONFIG_INFO (0x00000074)",
        patterns=(r"bad_system_config_info", r"0x0*00000074"),
        severity="critical",
        summary=(
            "Windows found missing or corrupted values in the system registry hive or Boot "
            "Configuration Data (BCD), preventing startup."
        ),
        causes=(
            "Corrupted SYSTEM registry hive after an interrupted shutdown or update",
            "Broken BCD settings (such as invalid memory/processor limits in msconfig)",
            "Failing SSD/HDD causing registry write corruption",
        ),
        fixes=(
            "Boot into Windows Recovery (WinRE) > Troubleshoot > Advanced options > Startup Repair.",
            "Use System Restore from WinRE to roll back to a restore point created before the failure.",
            "In WinRE Command Prompt, run: chkdsk C: /f and sfc /scannow /offbootdir=C:\\ /offwindir=C:\\Windows.",
            "Check bcdedit /enum in WinRE and delete any custom truncatememory or numproc overrides.",
        ),
    ),
    KnowledgeEntry(
        id="unmountable_boot_volume",
        title="UNMOUNTABLE_BOOT_VOLUME (0x000000ED)",
        patterns=(r"unmountable_boot_volume", r"0x0*000000ed"),
        severity="critical",
        summary=(
            "Windows could not mount the boot partition at startup. This usually points to NTFS "
            "file-system corruption, a loose SATA/NVMe connection, or a failing drive."
        ),
        causes=(
            "Corrupted NTFS volume metadata from an unexpected power loss",
            "Loose NVMe M.2 seating or failing SATA cable",
            "Hardware failure of the OS SSD/HDD",
        ),
        fixes=(
            "Boot from a Windows installation USB > Repair your computer > Command Prompt.",
            "Run chkdsk C: /r (or /f) to repair file-system errors on the Windows volume.",
            "Run bootrec /fixmbr, bootrec /fixboot, and bootrec /rebuildbcd if boot sectors are damaged.",
            "Back up data immediately and check drive SMART health once booted.",
        ),
    ),
    KnowledgeEntry(
        id="clock_watchdog_timeout",
        title="CLOCK_WATCHDOG_TIMEOUT (0x00000101)",
        patterns=(r"clock_watchdog_timeout", r"0x0*00000101"),
        severity="critical",
        summary=(
            "A secondary CPU core failed to respond to an expected clock interrupt in time — "
            "typically caused by an unstable CPU overclock/undervolt or outdated BIOS."
        ),
        causes=(
            "Unstable CPU overclock, Curve Optimizer undervolt, or insufficient Vcore",
            "Outdated motherboard BIOS lacking CPU microcode updates",
            "Thermal throttling or failing motherboard VRM / PSU",
        ),
        fixes=(
            "Reset CPU multiplier, voltage, and PBO/Curve Optimizer to stock defaults in BIOS.",
            "Update your motherboard BIOS to the latest stable release from the manufacturer.",
            "Monitor CPU package temperatures under load and reseat cooler/check pump if overheating.",
            "Update chipset drivers from AMD or Intel.",
        ),
    ),
    KnowledgeEntry(
        id="hyperv_virtualization_error",
        title="Virtualization / WSL2 / Hyper-V disabled (0x80370102)",
        patterns=(
            r"0x0*80370102",
            r"hcs_e_hyperv_not_installed",
            r"virtual machine platform",
            r"enable virtualization in the bios",
        ),
        severity="warning",
        summary=(
            "WSL2, Docker Desktop, or a virtual machine could not start because hardware "
            "virtualization or the Windows Hypervisor platform is turned off."
        ),
        causes=(
            "Intel VT-x or AMD SVM is disabled in BIOS/UEFI",
            "Windows 'Virtual Machine Platform' or 'Windows Hypervisor Platform' feature is off",
            "Running inside a VM without nested virtualization enabled",
        ),
        fixes=(
            "Check Task Manager > Performance > CPU to confirm whether Virtualization shows Enabled.",
            "Enable Intel VT-x / Virtualization Technology or AMD SVM Mode in BIOS/UEFI.",
            "Open 'Turn Windows features on or off', enable Virtual Machine Platform, and reboot.",
            "Run wsl --update in a terminal after rebooting.",
        ),
    ),
    KnowledgeEntry(
        id="windows_update_service_disabled",
        title="Windows Update service disabled or blocked (0x80070422)",
        patterns=(r"0x0*80070422", r"service cannot be started.*disabled"),
        severity="warning",
        summary=(
            "Windows Update, Microsoft Store, or Defender failed because a required background "
            "service (such as wuauserv or BITS) is disabled or blocked."
        ),
        causes=(
            "Windows Update (wuauserv) or Background Intelligent Transfer Service (BITS) startup is Disabled",
            "A third-party 'debloat' script or privacy tool disabled update services",
            "Group Policy or registry policy blocking updates",
        ),
        fixes=(
            "Press Win+R, open services.msc, and locate Windows Update and BITS.",
            "Set both services' Startup type to Manual (or Automatic Delayed Start) and click Start.",
            "Check that Windows Update Medic Service is not disabled by a third-party optimizer.",
            "Reboot and retry Windows Update or Microsoft Store downloads.",
        ),
    ),
    KnowledgeEntry(
        id="msi_install_fatal_error",
        title="Installer or .NET fatal error (0x80070643 / 1603)",
        patterns=(r"0x0*80070643", r"error 1603", r"fatal error during installation"),
        severity="warning",
        summary=(
            "A Windows Update, .NET runtime, or MSI application installer exited with a generic "
            "fatal installation error."
        ),
        causes=(
            "A pending reboot from an earlier install is locking files",
            "Corrupted .NET Framework or Windows Installer registration",
            "Insufficient free space on the Windows Recovery / EFI partition (for WinRE updates)",
        ),
        fixes=(
            "Restart Windows completely to clear pending file renames, then run the installer as administrator.",
            "Run Microsoft's .NET Framework Repair Tool or Program Install and Uninstall troubleshooter.",
            "Run sfc /scannow and DISM /Online /Cleanup-Image /RestoreHealth.",
            "If this happens on a WinRE security update (KB5034441-style), verify the Recovery partition has >= 250 MB free.",
        ),
    ),
    KnowledgeEntry(
        id="dll_not_found_0xc0000135",
        title="Application failed to initialize — missing .NET or DLL (0xc0000135)",
        patterns=(r"0x0*c0000135", r"status_dll_not_found"),
        severity="warning",
        summary=(
            "Windows could not locate a core DLL required to launch the executable — most "
            "commonly an older .NET Framework feature or deleted runtime dependency."
        ),
        causes=(
            ".NET Framework 3.5 (2.0/3.0) is not enabled in Windows Features",
            "Antivirus quarantined a required application DLL",
            "The app was extracted without its companion DLL files",
        ),
        fixes=(
            "Open 'Turn Windows features on or off' and enable '.NET Framework 3.5 (includes .NET 2.0 and 3.0)'.",
            "Check Windows Security > Protection history to see if a DLL was quarantined.",
            "Reinstall the application or extract the full archive into a clean folder.",
        ),
    ),
    KnowledgeEntry(
        id="tls_certificate_error",
        title="TLS / SSL certificate or clock mismatch (ERR_CERT_DATE_INVALID)",
        patterns=(
            r"err_cert_date_invalid",
            r"err_ssl_protocol_error",
            r"err_cert_authority_invalid",
            r"0x0*80090326",
        ),
        severity="warning",
        summary=(
            "Secure HTTPS connections failed because the certificate date looks invalid, the "
            "system clock is wrong, or a proxy/antivirus is intercepting TLS traffic."
        ),
        causes=(
            "Windows system date/time is wrong (common after a dead CMOS battery or dual-boot)",
            "Antivirus HTTPS scanning or a corporate/school SSL inspection proxy",
            "Outdated Windows root certificates or an expired server certificate",
        ),
        fixes=(
            "Open Settings > Time & language > Date & time and click 'Sync now'.",
            "Test in a private browser window or temporarily pause antivirus HTTPS scanning to isolate interception.",
            "Run OpenTrace's Network diagnostics tab to verify DNS is not redirecting to a captive portal.",
        ),
    ),
    KnowledgeEntry(
        id="usb_device_descriptor_failed",
        title="USB Device Descriptor Request Failed (Code 43)",
        patterns=(
            r"device descriptor request failed",
            r"usb device not recognized",
            r"code 43",
            r"0x0*000002b",
        ),
        severity="warning",
        summary=(
            "Windows detected a USB device or GPU/controller, but it failed to respond during "
            "initialization (Device Manager Code 43)."
        ),
        causes=(
            "A loose, damaged, or under-powered USB cable or hub",
            "Windows USB selective suspend or Fast Startup leaving the controller stuck",
            "A corrupted chipset/USB/GPU driver or failing hardware",
        ),
        fixes=(
            "Unplug the device, fully shut down the PC (unplug power for 30 seconds on desktops), and plug into a rear motherboard port.",
            "Open Device Manager, right-click the flagged device, choose Uninstall device, then Scan for hardware changes.",
            "Disable USB selective suspend in Power Options > Advanced power settings.",
            "Update your motherboard chipset and USB host controller drivers (or DDU + reinstall if Code 43 is on a GPU).",
        ),
    ),
)


_CODE_RE = re.compile(r"0x[0-9a-f]{4,16}", re.IGNORECASE)
_COMPILED_PATTERNS: tuple[tuple[KnowledgeEntry, tuple[re.Pattern[str], ...]], ...] = tuple(
    (entry, tuple(re.compile(pattern, re.IGNORECASE) for pattern in entry.patterns))
    for entry in KNOWLEDGE
)


def extract_codes(text: str) -> tuple[str, ...]:
    seen: list[str] = []
    for match in _CODE_RE.findall(text or ""):
        normalized = match.lower()
        if normalized not in seen:
            seen.append(normalized)
    return tuple(seen)


def analyze(text: str) -> AnalysisResult | None:
    """Match free-form error text against the local knowledge base."""
    query = (text or "").strip()
    if not query:
        return None

    normalized = query.lower()
    best_entry: KnowledgeEntry | None = None
    best_score = 0.0
    for entry, patterns in _COMPILED_PATTERNS:
        score = 0.0
        for compiled in patterns:
            match = compiled.search(normalized)
            if match:
                score += 10 + min(len(match.group(0)), 40) / 10
        if score > best_score:
            best_score = score
            best_entry = entry

    codes = extract_codes(query)
    if best_entry is None or best_score < 10:
        return AnalysisResult(query=query, entry=None, codes=codes, confidence="Low")

    confidence = "High" if codes else "Medium"
    return AnalysisResult(query=query, entry=best_entry, codes=codes, confidence=confidence)
