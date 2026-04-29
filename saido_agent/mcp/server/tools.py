"""MCP server — memory backend implementations.

Defines the :class:`MemoryBackend` protocol and the V1
:class:`EmbeddedMemoryBackend`, which operates on per-project markdown
corpora under ``$SAIDO_MEMORY_ROOT``. Each project is a hard tenant
boundary — there is no cross-project read path.

The embedded backend prefers SmartRAG for retrieval and falls back to a
lexical filesystem scan if SmartRAG is unavailable or its query path
errors. Writes are markdown files with YAML frontmatter; the SmartRAG
cache is invalidated on write so the next query sees the new note.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class MemoryResult(BaseModel):
    """A single hit from search or recall."""

    note_id: str
    title: Optional[str] = None
    excerpt: str
    score: float = 0.0
    project: str
    path: Optional[str] = None


class MemoryNote(BaseModel):
    """A full note returned by :meth:`MemoryBackend.cite`."""

    note_id: str
    title: Optional[str] = None
    project: str
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryWriteResult(BaseModel):
    """Returned by :meth:`MemoryBackend.write`."""

    note_id: str
    path: str
    project: str


@runtime_checkable
class MemoryBackend(Protocol):
    """Stable contract shared by V1 (embedded) and V2 (remote sidecar)."""

    def search(self, query: str, project: str, k: int = 5) -> list[MemoryResult]:
        ...

    def recall(self, topic: str, project: str, k: int = 8) -> list[MemoryResult]:
        ...

    def cite(self, note_id: str, project: str) -> Optional[MemoryNote]:
        ...

    def write(
        self,
        content: str,
        project: str,
        title: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> MemoryWriteResult:
        ...


def get_memory_root() -> Path:
    """Resolve the corpus root from ``$SAIDO_MEMORY_ROOT`` or default."""
    raw = os.environ.get(
        "SAIDO_MEMORY_ROOT", str(Path.home() / ".saido" / "memory")
    )
    return Path(raw).expanduser()


_SAFE_PROJECT_RE = re.compile(r"[^a-zA-Z0-9_\-]")


def project_dir(project: str, root: Optional[Path] = None) -> Path:
    """Per-project corpus path. Project = tenant (hard partition)."""
    safe = _SAFE_PROJECT_RE.sub("_", project) or "default"
    return (root or get_memory_root()) / safe


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)


class EmbeddedMemoryBackend:
    """V1 in-process backend backed by SmartRAG with a lexical fallback.

    SmartRAG instances are cached per project and invalidated on write.
    Construction is cheap; SmartRAG is loaded lazily on first use of a
    project so empty corpora do not fail to initialize.
    """

    def __init__(self, memory_root: Optional[Path] = None):
        self.memory_root = memory_root or get_memory_root()
        self.memory_root.mkdir(parents=True, exist_ok=True)
        self._rag_cache: dict[str, Any] = {}

    # --- Public API ---------------------------------------------------------

    def search(self, query: str, project: str, k: int = 5) -> list[MemoryResult]:
        rag = self._get_rag(project)
        if rag is None:
            return self._fallback_search(query, project, k)
        try:
            result = rag.query(query)
        except Exception:
            return self._fallback_search(query, project, k)
        normalized = self._normalize_smartrag(result, project, k)
        if not normalized:
            return self._fallback_search(query, project, k)
        return normalized

    def recall(self, topic: str, project: str, k: int = 8) -> list[MemoryResult]:
        return self.search(topic, project, k)

    def cite(self, note_id: str, project: str) -> Optional[MemoryNote]:
        path = project_dir(project, self.memory_root) / f"{note_id}.md"
        if not path.exists():
            return None
        text = path.read_text(encoding="utf-8")
        meta, body = self._split_frontmatter(text)
        title = meta.get("title") or meta.get("display_name")
        return MemoryNote(
            note_id=note_id,
            title=str(title) if title else None,
            project=project,
            content=body.strip(),
            metadata=meta,
        )

    def write(
        self,
        content: str,
        project: str,
        title: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> MemoryWriteResult:
        pdir = project_dir(project, self.memory_root)
        pdir.mkdir(parents=True, exist_ok=True)
        meta = dict(metadata or {})
        if title:
            meta["title"] = title
        meta.setdefault("created", datetime.now(timezone.utc).isoformat())
        meta.setdefault("source", "mcp")

        slug = self._slugify(title or content[:50])
        path = pdir / f"{slug}.md"
        n = 1
        while path.exists():
            n += 1
            path = pdir / f"{slug}-{n}.md"

        fm_lines = [f"{k}: {self._yaml_value(v)}" for k, v in meta.items()]
        document = "---\n" + "\n".join(fm_lines) + "\n---\n" + content.rstrip() + "\n"
        path.write_text(document, encoding="utf-8")

        # invalidate cache so next query sees the new note
        self._rag_cache.pop(project, None)

        return MemoryWriteResult(
            note_id=path.stem, path=str(path), project=project
        )

    # --- Internals ----------------------------------------------------------

    def _get_rag(self, project: str) -> Optional[Any]:
        if project in self._rag_cache:
            return self._rag_cache[project]
        try:
            from smartrag import SmartRAG  # type: ignore[import-not-found]
        except ImportError:
            return None
        pdir = project_dir(project, self.memory_root)
        pdir.mkdir(parents=True, exist_ok=True)
        try:
            rag = SmartRAG(str(pdir))
        except Exception:
            return None
        self._rag_cache[project] = rag
        return rag

    @staticmethod
    def _normalize_smartrag(
        result: Any, project: str, k: int
    ) -> list[MemoryResult]:
        items = (
            getattr(result, "results", None)
            or getattr(result, "citations", None)
            or getattr(result, "sources", None)
            or []
        )
        out: list[MemoryResult] = []
        for item in items[:k]:
            note_id = (
                getattr(item, "slug", None)
                or getattr(item, "id", None)
                or getattr(item, "title", None)
                or "unknown"
            )
            excerpt = (
                getattr(item, "excerpt", None)
                or getattr(item, "snippet", None)
                or getattr(item, "content", None)
                or ""
            )
            try:
                excerpt = str(excerpt)[:500]
            except Exception:
                excerpt = ""
            score_raw = getattr(item, "score", 0.0) or 0.0
            try:
                score = float(score_raw)
            except (TypeError, ValueError):
                score = 0.0
            title = getattr(item, "title", None)
            path = getattr(item, "path", None)
            out.append(
                MemoryResult(
                    note_id=str(note_id),
                    title=str(title) if title else None,
                    excerpt=excerpt,
                    score=score,
                    project=project,
                    path=str(path) if path else None,
                )
            )
        return out

    def _fallback_search(
        self, query: str, project: str, k: int
    ) -> list[MemoryResult]:
        pdir = project_dir(project, self.memory_root)
        if not pdir.exists():
            return []
        terms = set(re.findall(r"\w+", query.lower()))
        if not terms:
            return []

        scored: list[tuple[int, Path]] = []
        for path in pdir.glob("*.md"):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            text_terms = set(re.findall(r"\w+", text.lower()))
            overlap = len(terms & text_terms)
            if overlap > 0:
                scored.append((overlap, path))
        scored.sort(key=lambda pair: pair[0], reverse=True)

        out: list[MemoryResult] = []
        for score, path in scored[:k]:
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            meta, body = self._split_frontmatter(text)
            title = meta.get("title") or meta.get("display_name")
            out.append(
                MemoryResult(
                    note_id=path.stem,
                    title=str(title) if title else None,
                    excerpt=body.strip()[:500],
                    score=float(score),
                    project=project,
                    path=str(path),
                )
            )
        return out

    @staticmethod
    def _slugify(text: str) -> str:
        s = re.sub(r"\s+", "-", text.strip().lower())
        s = re.sub(r"[^a-z0-9\-]", "", s)
        return s[:60] or "note"

    @staticmethod
    def _yaml_value(v: Any) -> str:
        if isinstance(v, (list, dict)):
            return json.dumps(v)
        s = str(v)
        if any(c in s for c in ":\n#") or s != s.strip():
            escaped = s.replace('"', '\\"')
            return f'"{escaped}"'
        return s

    @staticmethod
    def _split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
        text = text.replace("\r\n", "\n")
        match = _FRONTMATTER_RE.match(text)
        if not match:
            return {}, text
        try:
            import yaml

            meta = yaml.safe_load(match.group(1)) or {}
            if not isinstance(meta, dict):
                meta = {}
        except Exception:
            meta = {}
        return meta, match.group(2)
