"""Saido Agent V2 — Council module.

Multi-perspective fan-out across N personas with synthesis, optional debate
rounds, and structured output. Local-first via vLLM; cloud synthesis is
opt-in via :class:`SynthesisMode`.

Public SDK surface:

    from saido_agent.council import Council

    council = Council()
    result = council.ask(
        "Should we migrate the gateway from REST to GraphQL?",
        project="saido",
        debate=True,
    )
    print(result.synthesis.recommendation)

For lower-level access, the schemas, registry, router, and orchestrator
are also re-exported.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional, Union

from .factory import build_council
from .orchestrator import CouncilOrchestrator, PersonaRunFn, SynthesizeFn
from .registry import PersonaRegistry
from .router import EmbedderFn, PersonaRouter
from .runtime import LLMClient
from .schemas import (
    CouncilQuery,
    CouncilResult,
    CouncilSynthesis,
    ModelTier,
    PersonaConfig,
    PersonaResponse,
    RoleTag,
    SynthesisMode,
)


class Council:
    """High-level convenience wrapper around :class:`CouncilOrchestrator`.

    Constructs a fully-wired orchestrator using
    :func:`saido_agent.council.factory.build_council`. Exposes both sync
    (:meth:`ask`) and async (:meth:`ask_async`) entry points; the sync
    method runs its own event loop and is intended for scripts and
    notebooks. The async method is the right choice from inside a
    FastAPI handler or any other live event loop.
    """

    def __init__(
        self,
        persona_dir: Optional[Union[Path, str]] = None,
        local_client: Optional[LLMClient] = None,
        cloud_client: Optional[LLMClient] = None,
        embedder: Optional[EmbedderFn] = None,
        auto_clients: bool = True,
    ):
        self._orchestrator = build_council(
            persona_dir=persona_dir,
            local_client=local_client,
            cloud_client=cloud_client,
            embedder=embedder,
            auto_clients=auto_clients,
        )

    @property
    def orchestrator(self) -> CouncilOrchestrator:
        """Direct access to the underlying orchestrator for advanced use."""
        return self._orchestrator

    def ask(
        self,
        query: Union[str, CouncilQuery],
        project: Optional[str] = None,
        **kwargs,
    ) -> CouncilResult:
        """Run a council query synchronously.

        ``query`` may be a plain string (in which case ``project`` is
        required and ``kwargs`` are forwarded to :class:`CouncilQuery`)
        or a fully-built :class:`CouncilQuery`.

        Do not call this from inside a running event loop — use
        :meth:`ask_async` there instead.
        """
        q = self._coerce(query, project, kwargs)
        return asyncio.run(self._orchestrator.ask(q))

    async def ask_async(
        self,
        query: Union[str, CouncilQuery],
        project: Optional[str] = None,
        **kwargs,
    ) -> CouncilResult:
        """Run a council query in the current event loop."""
        q = self._coerce(query, project, kwargs)
        return await self._orchestrator.ask(q)

    @staticmethod
    def _coerce(
        query: Union[str, CouncilQuery],
        project: Optional[str],
        kwargs: dict,
    ) -> CouncilQuery:
        if isinstance(query, CouncilQuery):
            return query
        if project is None:
            raise ValueError(
                "`project` is required when `query` is a string. "
                "Pass a CouncilQuery to skip this argument."
            )
        return CouncilQuery(query=query, project=project, **kwargs)


__all__ = [
    "Council",
    "CouncilOrchestrator",
    "CouncilQuery",
    "CouncilResult",
    "CouncilSynthesis",
    "EmbedderFn",
    "LLMClient",
    "ModelTier",
    "PersonaConfig",
    "PersonaRegistry",
    "PersonaResponse",
    "PersonaRouter",
    "PersonaRunFn",
    "RoleTag",
    "SynthesisMode",
    "SynthesizeFn",
    "build_council",
]
