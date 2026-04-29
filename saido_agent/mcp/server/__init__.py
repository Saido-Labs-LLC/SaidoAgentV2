"""Saido Agent V2 — MCP server subpackage.

Exposes the SaidoAgent knowledge engine to MCP clients (Claude Code, Cursor,
any other MCP-aware host) via stdio. Tools provided:

  - ``memory.search``  — keyword/semantic search over a project's corpus
  - ``memory.recall``  — wider-net recall on a topic
  - ``memory.cite``    — fetch a specific note by id
  - ``memory.write``   — append a new note to a project's corpus

V1: embedded — server imports SaidoAgent/SmartRAG in-process. Each project
gets its own corpus directory under ``$SAIDO_MEMORY_ROOT`` (default
``~/.saido/memory``).

V2: sidecar — see :mod:`.sidecar` for the planned RemoteMemoryBackend that
proxies to a long-lived SaidoAgent FastAPI server.

Run as: ``saido-memory-mcp`` (console script) or
``python -m saido_agent.mcp.server.server``.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from .server import main
from .sidecar import RemoteMemoryBackend, select_backend
from .tools import (
    EmbeddedMemoryBackend,
    MemoryBackend,
    MemoryNote,
    MemoryResult,
    MemoryWriteResult,
    get_memory_root,
    project_dir,
)

__all__ = [
    "EmbeddedMemoryBackend",
    "MemoryBackend",
    "MemoryNote",
    "MemoryResult",
    "MemoryWriteResult",
    "RemoteMemoryBackend",
    "get_memory_root",
    "main",
    "project_dir",
    "select_backend",
]
