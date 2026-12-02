"""SQLite store for optimization history, before/after snapshots, rollback, and custom profiles."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class OptimizationProposal:
    """A single explained, risk-classified, dry-run-capable optimization recommendation."""

    action_id: str
    module: str  # "network" | "system"
    title: str
    risk: str  # "low" | "medium" | "high"
    explanation: str
    command_preview: str
    reversible: bool
    compatible: bool = True
    compatibility_note: str = ""
    current_value: str = ""
    proposed_value: str = ""
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OptimizationRecord:
    """Persisted record of an applied optimization with its rollback snapshot."""

    id: str
    module: str
    action_id: str
    title: str
    risk: str
    explanation: str
    before_state: dict[str, Any]
    after_state: dict[str, Any]
    before_metric: str
    after_metric: str
    reversible: bool
    rolled_back: bool
    applied_at: str
    rolled_back_at: str = ""


@dataclass(frozen=True)
class SavedProfile:
    id: str
    name: str
    module: str
    settings: dict[str, Any]
    created_at: str


def default_history_db_path() -> Path:
    override = os.environ.get("OPENTRACE_DATA_DIR")
    if override:
        return Path(override) / "optimizer_history.db"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "OpenTrace" / "optimizer_history.db"


class OptimizerHistoryStore:
    """Persistent SQLite log for applied optimizations, rollback snapshots, and custom profiles."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_history_db_path()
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
                CREATE TABLE IF NOT EXISTS history (
                    id TEXT PRIMARY KEY,
                    module TEXT NOT NULL,
                    action_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    risk TEXT NOT NULL,
                    explanation TEXT NOT NULL,
                    before_state_json TEXT NOT NULL,
                    after_state_json TEXT NOT NULL,
                    before_metric TEXT NOT NULL DEFAULT '',
                    after_metric TEXT NOT NULL DEFAULT '',
                    reversible INTEGER NOT NULL DEFAULT 1,
                    rolled_back INTEGER NOT NULL DEFAULT 0,
                    applied_at TEXT NOT NULL,
                    rolled_back_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS profiles (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    module TEXT NOT NULL,
                    settings_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> OptimizationRecord:
        return OptimizationRecord(
            id=row["id"],
            module=row["module"],
            action_id=row["action_id"],
            title=row["title"],
            risk=row["risk"],
            explanation=row["explanation"],
            before_state=json.loads(row["before_state_json"]),
            after_state=json.loads(row["after_state_json"]),
            before_metric=row["before_metric"],
            after_metric=row["after_metric"],
            reversible=bool(row["reversible"]),
            rolled_back=bool(row["rolled_back"]),
            applied_at=row["applied_at"],
            rolled_back_at=row["rolled_back_at"],
        )

    def record_change(
        self,
        *,
        module: str,
        action_id: str,
        title: str,
        risk: str,
        explanation: str,
        before_state: dict[str, Any],
        after_state: dict[str, Any],
        before_metric: str = "",
        after_metric: str = "",
        reversible: bool = True,
    ) -> OptimizationRecord:
        rec_id = uuid.uuid4().hex[:10]
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO history (
                    id, module, action_id, title, risk, explanation,
                    before_state_json, after_state_json,
                    before_metric, after_metric, reversible, rolled_back, applied_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    rec_id,
                    module,
                    action_id,
                    title,
                    risk,
                    explanation,
                    json.dumps(before_state),
                    json.dumps(after_state),
                    before_metric,
                    after_metric,
                    1 if reversible else 0,
                    now,
                ),
            )
        rec = self.get_record(rec_id)
        assert rec is not None
        return rec

    def get_record(self, record_id: str) -> OptimizationRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM history WHERE id = ?", (record_id,)).fetchone()
        return self._row_to_record(row) if row is not None else None

    def list_history(self, module: str | None = None, limit: int = 100) -> list[OptimizationRecord]:
        with self._connect() as conn:
            if module:
                rows = conn.execute(
                    "SELECT * FROM history WHERE module = ? ORDER BY applied_at DESC, rowid DESC LIMIT ?",
                    (module, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM history ORDER BY applied_at DESC, rowid DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def mark_rolled_back(self, record_id: str) -> OptimizationRecord | None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            conn.execute(
                "UPDATE history SET rolled_back = 1, rolled_back_at = ? WHERE id = ?",
                (now, record_id),
            )
        return self.get_record(record_id)

    def update_after_metric(self, record_id: str, after_metric: str) -> OptimizationRecord | None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE history SET after_metric = ? WHERE id = ?",
                (after_metric, record_id),
            )
        return self.get_record(record_id)

    def save_profile(self, *, name: str, module: str, settings: dict[str, Any]) -> SavedProfile:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Profile name cannot be empty")
        pid = uuid.uuid4().hex[:8]
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO profiles (id, name, module, settings_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (pid, clean_name, module, json.dumps(settings), now),
            )
        return SavedProfile(
            id=pid,
            name=clean_name,
            module=module,
            settings=settings,
            created_at=now,
        )

    def list_profiles(self, module: str | None = None) -> list[SavedProfile]:
        with self._connect() as conn:
            if module:
                rows = conn.execute(
                    "SELECT * FROM profiles WHERE module = ? ORDER BY created_at DESC",
                    (module,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM profiles ORDER BY created_at DESC").fetchall()
        return [
            SavedProfile(
                id=row["id"],
                name=row["name"],
                module=row["module"],
                settings=json.loads(row["settings_json"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def delete_profile(self, profile_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
            return cur.rowcount > 0
