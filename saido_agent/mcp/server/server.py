"""MCP server — stdio entry point.

Exposes ``memory.search``, ``memory.recall``, ``memory.cite``, and
``memory.write`` as MCP tools to any MCP-aware host. Defaults to the
embedded backend (SmartRAG in-process); swap to the remote backend via
:envvar:`SAIDO_MEMORY_BACKEND`.

Run::

    saido-memory-mcp                       # via console script
    python -m saido_agent.mcp.server.server  # equivalent

Wire into Claude Code by adding to ``~/.claude.json``::

    {
      "mcpServers": {
        "saido-memory": {
          "command": "saido-memory-mcp",
          "env": {"SAIDO_MEMORY_ROOT": "C:\\\\Users\\\\jcapa\\\\.saido\\\\memory"}
        }
      }
    }

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

import sys
from typing import Optional

from .sidecar import select_backend


def main() -> None:
    """Run the MCP stdio server."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        sys.stderr.write(
            "ERROR: The `mcp` package is required to run the SaidoAgent MCP server.\n"
            "Install with: pip install 'saido-agent[mcp]'  or  pip install mcp\n"
        )
        sys.exit(1)

    backend = select_backend()
    mcp = FastMCP("saido-memory")

    @mcp.tool()
    def search(query: str, project: str, k: int = 5) -> dict:
        """Search a project's memory for notes matching the query.

        Args:
            query: Natural-language search query.
            project: Tenant boundary (e.g. ``saido``, ``parryai``, ``flowtate``).
            k: Maximum number of results to return.

        Returns:
            ``{"results": [{note_id, title, excerpt, score, project, path}, ...]}``
        """
        results = backend.search(query, project, k)
        return {"results": [r.model_dump() for r in results]}

    @mcp.tool()
    def recall(topic: str, project: str, k: int = 8) -> dict:
        """Wider-net recall on a topic.

        Use when ``search`` returns too narrow a slice and you want more
        breadth on a concept.

        Args:
            topic: Topic phrase to recall.
            project: Tenant boundary.
            k: Maximum number of results.

        Returns:
            ``{"results": [...]}``
        """
        results = backend.recall(topic, project, k)
        return {"results": [r.model_dump() for r in results]}

    @mcp.tool()
    def cite(note_id: str, project: str) -> dict:
        """Fetch the full content of a specific note for citation.

        Args:
            note_id: The note's slug, as returned by ``search`` or ``recall``.
            project: Tenant boundary.

        Returns:
            ``{"note": {note_id, title, content, metadata}}`` or
            ``{"note": null}`` if the note does not exist.
        """
        note = backend.cite(note_id, project)
        return {"note": note.model_dump() if note else None}

    @mcp.tool()
    def write(
        content: str, project: str, title: Optional[str] = None
    ) -> dict:
        """Append a new memory note to a project's corpus.

        The note is stored as markdown with YAML frontmatter under
        ``$SAIDO_MEMORY_ROOT/<project>/<slug>.md``. Frontmatter is generated
        from ``title`` plus auto-added ``created`` timestamp and ``source``
        marker.

        Args:
            content: Markdown body of the note (no frontmatter — added
                automatically).
            project: Tenant boundary.
            title: Optional human-readable title; used to derive the slug.

        Returns:
            ``{"note_id", "path", "project"}``
        """
        result = backend.write(content, project, title=title)
        return result.model_dump()

    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
