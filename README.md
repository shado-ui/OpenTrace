# OpenTrace

**Local-first PC diagnostics for Windows.** Open one app, see what your machine is doing, paste the error you are stuck on, and get a plain-English explanation with fixes to try.

[![License: MIT](https://img.shields.io/badge/license-MIT-2dd4bf.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-5b8cff.svg)](https://www.python.org/)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0b0e14.svg)](#requirements)
[![Version: 0.5.0](https://img.shields.io/badge/version-0.5.0-5b8cff.svg)](#roadmap)

![OpenTrace system overview](docs/screenshots/overview.png)

## Why

Fixing a PC usually means opening fifteen browser tabs, guessing which Reddit thread is current, and running commands you do not understand. OpenTrace puts the useful parts in one place:

- **See the machine first.** Live CPU, memory, storage, GPU, and Windows details without digging through Settings.
- **Translate the error.** Paste a stop code or crash message and get a short explanation, likely causes, and ordered fixes.
- **Pinpoint network & driver faults.** Compare Windows DNS against public resolvers, measure gateway/internet packet loss, and spot Device Manager errors or aged drivers.
- **Keep fixes offline.** Browse and add troubleshooting guides in a local SQLite library. No account, no telemetry, no uploads.

## What works in v0.5

| Area | Status |
| --- | --- |
| Dark desktop UI (PySide6) with `Ctrl+1..0` navigation & `Ctrl+K` global search | Working |
| Live CPU load, cores, clock speed, memory, storage, GPU, Windows info | Working |
| System health: Disk SMART/temp/wear, battery health/cycles, startup apps, stopped auto services, USB | Working |
| Error analyzer (40 rules), drag & drop `.log` grouping, Windows Event Viewer, PE missing-DLL check | Working |
| Fix verification: re-tests DNS, network, services, or Device Manager errors after applying a fix | Working |
| Network diagnostics & toolkit: adapters, VPN detection, ping loss/jitter, UDP DNS, Wi-Fi signal, TCP port check, traceroute | Working |
| **Optimization Center**: `Scan → Analyze → Review → Apply → Verify`, Dry-Run mode, risk tags, SQLite Rollback History | Working |
| **Network Optimizer & Ping Optimizer**: DNS benchmark/switcher, DNS cache, TCP/MTU inspection, profiles, live RTT chart, baseline deltas | Working |
| **System Optimizer**: aged temp cleanup preview, startup impact (`StartupApproved`), power plans, process audit, duplicate/large-file finder | Working |
| Driver checker: PnP inventory, Device Manager error codes, official vendor links, Markdown export | Working |
| Fix library: SQLite-backed search, local guides, voting, GitHub PR export | Working |
| One-click HTML diagnostic report & local Python plugin loader | Working |

### Optimization Center, Network Optimizer & Ping Optimizer

Every optimization in OpenTrace separates **diagnostics**, **recommendations**, and **user-approved changes**:

- **Dry-Run Mode** previews exact Windows commands and before/after values without modifying your system.
- **SQLite Rollback & History** (`%LOCALAPPDATA%\OpenTrace\optimizer_history.db`) snapshots previous DNS servers, TCP Auto-Tuning level, power plan GUIDs, and `StartupApproved` flags so changes can be reversed cleanly.
- **Ping Optimizer** plots live RTT samples, computes RFC-style jitter and a 0–100 stability score, compares targets, and measures before/after deltas honestly without fake ping promises.

![OpenTrace optimization center](docs/screenshots/opt_center.png)

![OpenTrace ping optimizer](docs/screenshots/ping_opt.png)

### System health & one-click HTML report

- **System health** reads `Get-PhysicalDisk` / `Get-StorageReliabilityCounter` (health, temperature, SSD wear, power-on hours), battery capacity/wear/cycle count, `HKCU`/`HKLM` Run startup items, `Win32_Service` (highlighting automatic services that stopped unexpectedly), USB devices, and custom plugins in `%LOCALAPPDATA%\OpenTrace\plugins`.
- **Full HTML report** gathers hardware, disk/battery health, flagged drivers, network checks, stopped auto services, and recent critical Event Viewer entries into one self-contained, hostname-redacted `.html` file.

![OpenTrace system health](docs/screenshots/health.png)

### Error analyzer coverage

The local knowledge base currently covers 40 entries, including:

- `0xc0000005` access violations, `IRQL_NOT_LESS_OR_EQUAL`, `PAGE_FAULT_IN_NONPAGED_AREA`
- `CRITICAL_PROCESS_DIED`, `WHEA_UNCORRECTABLE_ERROR`, `DPC_WATCHDOG_VIOLATION`, `CLOCK_WATCHDOG_TIMEOUT`
- `VIDEO_TDR_FAILURE`, `VIDEO_DXGKRNL_FATAL_ERROR`, `BAD_SYSTEM_CONFIG_INFO`, `UNMOUNTABLE_BOOT_VOLUME`
- `0xc000007b`, `0xc0000142`, `0xc0000135`, missing Visual C++ / DirectX / .NET runtimes
- `0x80070005`, `0x80004005`, `0x80070422`, `0x80070643`, Windows Update and component-store failures
- DNS, TLS certificate/clock mismatch, WSL2/Hyper-V (`0x80370102`), USB Code 43, and browser network errors

Each match returns a severity, a summary, likely causes, and numbered fixes. Unknown messages get a fallback checklist and a link to submit the error.

![OpenTrace error analyzer](docs/screenshots/analyzer.png)

### Network diagnostics & Driver checker

- **Network diagnostics** inspects active adapters and VPN tunnels, samples gateway and public-IP (`1.1.1.1`, `8.8.8.8`) latency, jitter, and packet loss, compares Windows' system resolver against Cloudflare, Google, and Quad9 over UDP, and prints a plain-English verdict.
- **Driver checker** scans `Win32_PnPSignedDriver` and `Win32_PnPEntity` error codes, highlights Device Manager failures (Code 10, 28, 43, 52, etc.), unsigned drivers, and aged non-Microsoft hardware drivers, and exports a clean Markdown report.

![OpenTrace network diagnostics](docs/screenshots/network.png)

![OpenTrace driver checker](docs/screenshots/drivers.png)

### Fix library (SQLite)

Ships with 16 curated troubleshooting guides stored in a local SQLite database (`%LOCALAPPDATA%\OpenTrace\fix_library.db`, overridable via `OPENTRACE_DATA_DIR`). Search by error code or symptom, record upvotes / `"This worked"` confirmations, add your own local fixes, or copy formatted Markdown for a GitHub PR or issue.

![OpenTrace fix library](docs/screenshots/fixes.png)

## Requirements

- Windows 10 or Windows 11
- Python 3.10+ for running from source
- No administrator rights are required to view the dashboard. Some fixes in the analyzer need an elevated terminal.

GPU details are read through Windows CIM (`Win32_VideoController`), with NVIDIA's `nvidia-smi` used to improve VRAM and driver data when available. CPU, RAM, storage, and uptime come from `psutil`.

## Run from source

```powershell
git clone https://github.com/shado-ui/OpenTrace.git
cd OpenTrace
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m opentrace
```

You can also run `python main.py`.

## Build a standalone executable

```powershell
pip install -r requirements-dev.txt
python scripts/make_icon.py
pyinstaller opentrace.spec
```

The windowed executable is written to `dist\OpenTrace.exe`.

## Tests

```powershell
python -m unittest discover -s tests -v
```

The tests cover error matching, fallback behavior, and the formatting helpers.

## Project layout

```text
opentrace/
  analyzer.py        Local error knowledge base (40 entries) and matcher
  drivers.py         PnP driver inventory, error code flags, vendor links, export
  events.py          Event Viewer reader, smart log grouping, PE DLL checker
  fix_library.py     SQLite-backed local & community troubleshooting guides
  hardware.py        psutil + Windows CIM collectors
  health.py          Disk SMART, battery health, startup apps, services, USB
  network.py         Adapters, ping loss/jitter, UDP DNS, Wi-Fi, port check, tracert
  plugins.py         Local Python diagnostic plugin loader
  report.py          One-click self-contained HTML diagnostic report builder
  search.py          Global search across error rules and fix library
  theme.py           Dark palette and Qt stylesheet
  verify.py          Fix verification engine (DNS, network, drivers, services)
  app.py             Application bootstrap, icon, dark title bar
  ui/
    main_window.py   Sidebar, Ctrl+1..6, Ctrl+K search, HTML report export
    overview.py      Live hardware dashboard
    health_page.py   Disk SMART, battery, services, startup, USB, plugins UI
    analyzer_page.py Error input, log drop, Event Viewer, PE check, verify UI
    network_page.py  Network diagnostics & toolkit UI
    drivers_page.py  Driver inventory table, inspector, vendor links, export
    fixes_page.py    Searchable SQLite fix library UI + Add Fix dialog
scripts/
  capture_screenshots.py
  make_icon.py
tests/
  test_analyzer.py
  test_drivers.py
  test_fix_library.py
  test_health_and_events.py
  test_network.py
  test_report_and_plugins.py
.github/workflows/
  ci.yml             Ruff + unittest verification on Windows
  release.yml        Tag-triggered PyInstaller build & release
```

## Privacy

OpenTrace does not include analytics, crash reporting, or a telemetry client. Hardware, driver, and error analysis data stays local. The only external process calls are read-only built-in Windows tools (`powershell` for CIM/NetTCPIP, `ping`, and `nvidia-smi` when installed). Network diagnostics only performs pings and DNS queries when you explicitly click **Run check**. Nothing is written outside the app/local data folder except when you explicitly copy or export a report.

## Roadmap

- **v0.2 (done)** — Network diagnostics (DNS comparison, latency/jitter, packet loss, adapter & VPN checks) and Driver checker (PnP inventory, Device Manager error codes, Markdown export).
- **v0.3 (done)** — SQLite-backed Fix library with search, local guide creation, upvotes / `"This worked"` tracking, and GitHub PR Markdown export.
- **Later** — Signed releases, more error coverage, SMART disk health details, and localization.

## Contributing

Issues and feature requests are enabled. Pull requests are welcome.

Good first contributions:

1. **Add an error entry.** Append a `KnowledgeEntry` in [`opentrace/analyzer.py`](opentrace/analyzer.py) with clear causes and safe, ordered fixes. Add a test in `tests/test_analyzer.py`.
2. **Improve hardware coverage.** Better GPU VRAM detection, multi-GPU handling, or ARM64 Windows details.
3. **Polish the UI.** Accessibility, keyboard navigation, high-DPI edge cases, or a better empty state.

Please keep the project local-first: no telemetry, no required accounts, and no destructive commands presented as a first step. Run the tests before opening a PR.

## License

[MIT](LICENSE) © 2026 OpenTrace contributors.

## Disclaimer

OpenTrace offers general troubleshooting guidance, not a professional repair service. Back up important data before changing drivers, BIOS settings, or system files. Commands shown in fixes are suggestions; review them before running anything as administrator.
