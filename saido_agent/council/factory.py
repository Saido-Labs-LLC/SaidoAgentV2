"""Council module — factory.

Convenience constructor that wires registry + router + runtime + synthesizer
into a ready-to-use :class:`CouncilOrchestrator`. Auto-detects local and cloud
LLM clients from the environment.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Union

from .orchestrator import CouncilOrchestrator
from .registry import PersonaRegistry
from .router import EmbedderFn, PersonaRouter
from .runtime import LLMClient, PersonaRunner, make_cloud_client, make_local_client
from .synthesis import Synthesizer

DEFAULT_PERSONA_DIR = Path(__file__).parent / "personas"


def build_council(
    persona_dir: Optional[Union[Path, str]] = None,
    local_client: Optional[LLMClient] = None,
    cloud_client: Optional[LLMClient] = None,
    embedder: Optional[EmbedderFn] = None,
    auto_clients: bool = True,
) -> CouncilOrchestrator:
    """Construct a fully-wired :class:`CouncilOrchestrator`.

    Args:
        persona_dir: Override the persona corpus path. Defaults to the
            packaged ``saido_agent/council/personas/`` directory.
        local_client: Inject a custom local LLM client. If ``None`` and
            ``auto_clients=True``, one is constructed from environment vars.
        cloud_client: Inject a custom cloud LLM client. If ``None`` and
            ``auto_clients=True``, one is constructed from
            ``ANTHROPIC_API_KEY``.
        embedder: Optional embedding similarity function for richer routing.
            Falls back to lexical scoring when ``None``.
        auto_clients: When ``True`` (default), unprovided clients are
            auto-built from the environment. Set ``False`` for tests or
            when you want to fail fast on missing clients.

    Returns:
        A :class:`CouncilOrchestrator` ready to receive
        :class:`CouncilQuery` requests.
    """
    pdir = Path(persona_dir) if persona_dir else DEFAULT_PERSONA_DIR
    registry = PersonaRegistry(pdir)
    registry.load_all()
    router = PersonaRouter(registry, embedder=embedder)

    if auto_clients:
        if local_client is None:
            local_client = make_local_client()
        if cloud_client is None:
            cloud_client = make_cloud_client()

    runner = PersonaRunner(local_client=local_client, cloud_client=cloud_client)
    synthesizer = Synthesizer(
        local_client=local_client, cloud_client=cloud_client
    )

    return CouncilOrchestrator(
        registry=registry,
        router=router,
        run_persona=runner,
        synthesize=synthesizer,
    )
