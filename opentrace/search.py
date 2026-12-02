"""Global search across error rules and the SQLite fix library."""

from __future__ import annotations

from dataclasses import dataclass

from .analyzer import KNOWLEDGE
from .fix_library import FixLibrary


@dataclass(frozen=True)
class GlobalSearchHit:
    kind: str  # "error", "fix"
    item_id: str
    title: str
    subtitle: str


def global_search(
    query: str, library: FixLibrary | None = None, limit: int = 20
) -> list[GlobalSearchHit]:
    q = (query or "").strip().lower()
    if not q:
        return []

    hits: list[GlobalSearchHit] = []
    for entry in KNOWLEDGE:
        blob = f"{entry.id} {entry.title} {entry.summary} {' '.join(entry.patterns)}".lower()
        if q in blob:
            hits.append(
                GlobalSearchHit(
                    kind="error",
                    item_id=entry.id,
                    title=entry.title,
                    subtitle=f"Error Analyzer · {entry.severity.upper()}",
                )
            )

    lib = library or FixLibrary()
    for fix in lib.search(q):
        hits.append(
            GlobalSearchHit(
                kind="fix",
                item_id=fix.id,
                title=fix.title,
                subtitle=f"Fix Library · {fix.category} · ✓ {fix.worked_count} worked",
            )
        )
    return hits[:limit]
