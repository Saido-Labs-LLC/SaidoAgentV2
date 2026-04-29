"""MCP server — V2 sidecar stubs.

When SaidoAgent runs as a long-lived FastAPI service, the MCP server can
shed its in-process backend and become a thin HTTP client. This module
documents that future shape with non-functional stubs.

To activate the V2 backend at MCP startup time, set::

    export SAIDO_MEMORY_BACKEND=remote
    export SAIDO_MEMORY_API_URL=https://saido.local
    export SAIDO_MEMORY_API_KEY=...   # optional bearer token

Then implement the marked TODOs against SaidoAgent's REST API surface.
The contract that needs to land server-side:

    POST /v1/memory/search   { query, project, k }     -> { results: [...] }
    POST /v1/memory/recall   { topic, project, k }     -> { results: [...] }
    GET  /v1/memory/cite     ?note_id=&project=        -> { note: {...} }
    POST /v1/memory/write    { content, project, ... } -> { note_id, path }

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

import os
from typing import Any, Optional

from .tools import (
    EmbeddedMemoryBackend,
    MemoryBackend,
    MemoryNote,
    MemoryResult,
    MemoryWriteResult,
)


class RemoteMemoryBackend:
    """V2 stub. Proxies the :class:`MemoryBackend` protocol to a remote
    SaidoAgent FastAPI server.

    The constructor reads :envvar:`SAIDO_MEMORY_API_URL` and the optional
    :envvar:`SAIDO_MEMORY_API_KEY`. All methods raise
    :class:`NotImplementedError` until the V2 wiring lands; the embedded
    backend remains the default until then.
    """

    def __init__(
        self,
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: float = 30.0,
    ):
        self.api_url = (
            api_url
            or os.environ.get("SAIDO_MEMORY_API_URL")
            or "http://localhost:8000"
        )
        self.api_key = api_key or os.environ.get("SAIDO_MEMORY_API_KEY")
        self.timeout = timeout

    def search(self, query: str, project: str, k: int = 5) -> list[MemoryResult]:
        raise NotImplementedError(
            "RemoteMemoryBackend is a V2 stub. Implement against "
            "POST /v1/memory/search when the SaidoAgent sidecar is enabled."
        )

    def recall(self, topic: str, project: str, k: int = 8) -> list[MemoryResult]:
        raise NotImplementedError(
            "V2 stub — implement against POST /v1/memory/recall."
        )

    def cite(self, note_id: str, project: str) -> Optional[MemoryNote]:
        raise NotImplementedError(
            "V2 stub — implement against GET /v1/memory/cite."
        )

    def write(
        self,
        content: str,
        project: str,
        title: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> MemoryWriteResult:
        raise NotImplementedError(
            "V2 stub — implement against POST /v1/memory/write."
        )


def select_backend() -> MemoryBackend:
    """Return the configured backend.

    V1 (default): embedded; SmartRAG/SaidoAgent loaded in-process.
    V2 (opt-in via ``SAIDO_MEMORY_BACKEND=remote``): :class:`RemoteMemoryBackend`.

    Selection happens once at MCP server startup; switching backends at
    runtime is intentionally not supported — restart the server instead.
    """
    mode = os.environ.get("SAIDO_MEMORY_BACKEND", "embedded").lower()
    if mode == "remote":
        backend: MemoryBackend = RemoteMemoryBackend()
        return backend
    return EmbeddedMemoryBackend()
