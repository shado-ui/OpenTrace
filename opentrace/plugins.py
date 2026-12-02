"""Lightweight local diagnostic plugin loader and protocol."""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PluginCheckResult:
    plugin_id: str
    name: str
    version: str
    status: str  # "live", "warning", "critical", "info"
    summary: str
    details: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class LoadedPlugin:
    id: str
    name: str
    version: str
    description: str
    author: str
    path: Path
    runner: Callable[[], Any]


_SAMPLE_PLUGIN = '''"""Example OpenTrace diagnostic plugin."""

PLUGIN_META = {
    "id": "hosts-file-check",
    "name": "Hosts File Sanity Check",
    "version": "1.0.0",
    "description": "Counts custom entries in the Windows hosts file.",
    "author": "OpenTrace",
}


def run():
    from pathlib import Path
    hosts = Path(r"C:\\Windows\\System32\\drivers\\etc\\hosts")
    if not hosts.exists():
        return {"status": "warning", "summary": "Hosts file not found."}
    entries = [
        line.strip()
        for line in hosts.read_text(encoding="utf-8", errors="ignore").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    status = "warning" if len(entries) > 25 else "live"
    return {
        "status": status,
        "summary": f"{len(entries)} custom hosts mapping(s) active.",
        "details": entries[:10],
    }
'''


def default_plugins_dir() -> Path:
    override = os.environ.get("OPENTRACE_PLUGINS_DIR")
    if override:
        return Path(override)
    data_override = os.environ.get("OPENTRACE_DATA_DIR")
    if data_override:
        return Path(data_override) / "plugins"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "OpenTrace" / "plugins"


def write_sample_plugin(plugins_dir: Path | None = None) -> Path:
    directory = plugins_dir or default_plugins_dir()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "hosts_check.py"
    if not target.exists():
        target.write_text(_SAMPLE_PLUGIN, encoding="utf-8")
    return target


def discover_plugins(plugins_dir: Path | None = None) -> tuple[LoadedPlugin, ...]:
    """Load valid .py plugins from the OpenTrace plugins directory."""
    directory = plugins_dir or default_plugins_dir()
    if not directory.is_dir():
        return ()

    loaded: list[LoadedPlugin] = []
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"opentrace_plugin_{path.stem}", path)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            meta = getattr(module, "PLUGIN_META", None)
            runner = getattr(module, "run", None)
            if not isinstance(meta, dict) or not callable(runner):
                continue
            loaded.append(
                LoadedPlugin(
                    id=str(meta.get("id") or path.stem),
                    name=str(meta.get("name") or path.stem),
                    version=str(meta.get("version") or "0.1.0"),
                    description=str(meta.get("description") or ""),
                    author=str(meta.get("author") or "Community"),
                    path=path,
                    runner=runner,
                )
            )
        except Exception:
            continue
    return tuple(loaded)


def execute_plugin(plugin: LoadedPlugin) -> PluginCheckResult:
    """Run a single plugin safely and normalize its return value."""
    try:
        raw = plugin.runner()
        if isinstance(raw, PluginCheckResult):
            return raw
        if isinstance(raw, dict):
            status = str(raw.get("status") or "info").lower()
            if status not in {"live", "warning", "critical", "info"}:
                status = "info"
            details = tuple(str(x) for x in (raw.get("details") or ()))
            return PluginCheckResult(
                plugin_id=plugin.id,
                name=plugin.name,
                version=plugin.version,
                status=status,
                summary=str(raw.get("summary") or "Completed"),
                details=details,
            )
        return PluginCheckResult(
            plugin_id=plugin.id,
            name=plugin.name,
            version=plugin.version,
            status="info",
            summary=str(raw),
        )
    except Exception as exc:
        return PluginCheckResult(
            plugin_id=plugin.id,
            name=plugin.name,
            version=plugin.version,
            status="critical",
            summary=f"Plugin raised an error: {exc}",
        )


def run_all_plugins(plugins_dir: Path | None = None) -> tuple[PluginCheckResult, ...]:
    return tuple(execute_plugin(plugin) for plugin in discover_plugins(plugins_dir))
