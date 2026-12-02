# OpenTrace

**Local-first PC diagnostics for Windows.** Open one app, see what your machine is doing, paste the error you are stuck on, and get a plain-English explanation with fixes to try.

[![License: MIT](https://img.shields.io/badge/license-MIT-2dd4bf.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-5b8cff.svg)](https://www.python.org/)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0b0e14.svg)](#requirements)
[![Status: alpha](https://img.shields.io/badge/status-alpha-f5b544.svg)](#roadmap)

![OpenTrace system overview](docs/screenshots/overview.png)

## Why

Fixing a PC usually means opening fifteen browser tabs, guessing which Reddit thread is current, and running commands you do not understand. OpenTrace puts the useful parts in one place:

- **See the machine first.** Live CPU, memory, storage, GPU, and Windows details without digging through Settings.
- **Translate the error.** Paste a stop code or crash message and get a short explanation, likely causes, and ordered fixes.
- **Stay local.** No account, no telemetry, no uploads. The scanner and analyzer run on your PC.

## What works in v0.1

| Area | Status |
| --- | --- |
| Dark desktop UI (PySide6) | Working |
| Live CPU load, cores, clock speed | Working |
| Live memory usage and availability | Working |
| Storage usage across fixed volumes | Working |
| GPU inventory: name, driver, VRAM, driver date | Working |
| Windows edition, version, build, architecture, uptime | Working |
| Error analyzer with 30 common Windows errors | Working |
| Network diagnostics | Planned for v0.2 |
| Driver checker | Planned for v0.2 |
| Community fix library (SQLite) | Planned for v0.3 |

### Error analyzer coverage

The local knowledge base currently covers 30 entries, including:

- `0xc0000005` access violations, `IRQL_NOT_LESS_OR_EQUAL`, `PAGE_FAULT_IN_NONPAGED_AREA`
- `CRITICAL_PROCESS_DIED`, `WHEA_UNCORRECTABLE_ERROR`, `DPC_WATCHDOG_VIOLATION`
- `0xc000007b`, `0xc0000142`, missing Visual C++ / DirectX runtimes
- `0x80070005`, `0x80004005`, Windows Update and component-store failures
- DNS, connection timeout, and browser network errors

Each match returns a severity, a summary, likely causes, and numbered fixes. Unknown messages get a fallback checklist and a link to submit the error.

![OpenTrace error analyzer](docs/screenshots/analyzer.png)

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
  analyzer.py        Local error knowledge base and matcher
  hardware.py        psutil + Windows CIM collectors
  theme.py           Dark palette and Qt stylesheet
  app.py             Application bootstrap, icon, dark title bar
  ui/
    main_window.py   Sidebar and page stack
    overview.py      Live hardware dashboard
    analyzer_page.py Error input and diagnosis view
    placeholder.py   Roadmap pages
scripts/
  capture_screenshots.py
  make_icon.py
tests/
  test_analyzer.py
```

## Privacy

OpenTrace does not include analytics, crash reporting, or a network client. Hardware data is collected locally. The only external process calls are read-only Windows tools (`powershell` for CIM and `nvidia-smi` when installed). Nothing is written outside the app folder except when you explicitly copy or save something.

## Roadmap

- **v0.2** — Network diagnostics (DNS, latency, packet loss, adapter checks) and a driver inventory with outdated-driver hints.
- **v0.3** — SQLite-backed community fix library with search, review, and PR-based contributions.
- **Later** — Exportable diagnostic reports, more error coverage, signed releases, and localization.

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
