"""Saido Agent V2 — Council module.

Multi-perspective fan-out across N personas with synthesis, optional debate
rounds, and structured output. Local-first via vLLM; cloud synthesis is
opt-in via :class:`SynthesisMode`.

Public surface re-exports the schemas, registry, router, and orchestrator.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from .orchestrator import CouncilOrchestrator, PersonaRunFn, SynthesizeFn
from .registry import PersonaRegistry
from .router import EmbedderFn, PersonaRouter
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

__all__ = [
    "CouncilOrchestrator",
    "CouncilQuery",
    "CouncilResult",
    "CouncilSynthesis",
    "EmbedderFn",
    "ModelTier",
    "PersonaConfig",
    "PersonaRegistry",
    "PersonaResponse",
    "PersonaRouter",
    "PersonaRunFn",
    "RoleTag",
    "SynthesisMode",
    "SynthesizeFn",
]
