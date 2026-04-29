"""Council module — Pydantic schemas.

Data contracts for council queries, persona configs, per-persona responses,
and synthesis output. Synthesis output is structured (consensus / divergence /
recommendation / confidence) so callers can programmatically gate on it.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class ModelTier(str, Enum):
    """Where to route a persona's inference call."""

    LOCAL = "local"
    CLOUD = "cloud"
    AUTO = "auto"


class SynthesisMode(str, Enum):
    """Where to route the synthesis step. Default is local Qwen 14B; cloud is opt-in."""

    LOCAL = "local"
    CLOUD = "cloud"


class RoleTag(str, Enum):
    """Standard role labels used for routing and rendering."""

    SECURITY = "security"
    PERFORMANCE = "performance"
    MAINTAINABILITY = "maintainability"
    DEVIL = "devil"
    SIMPLICITY = "simplicity"
    SCALABILITY = "scalability"
    DX = "dx"
    COMPLIANCE = "compliance"
    ARCHITECTURE = "architecture"
    GENERAL = "general"


class PersonaConfig(BaseModel):
    """Lightweight persona descriptor — many personas share one runtime."""

    name: str = Field(..., description="Stable identifier, e.g. 'security-engineer'")
    display_name: str = Field(..., description="Human-readable name")
    description: str = Field(..., description="One-line summary used for routing")
    system_prompt: str = Field(..., description="Persona system prompt; cached in vLLM")
    knowledge_dir: Optional[str] = Field(
        default=None,
        description="Per-persona SmartRAG corpus path; None disables persona-private knowledge",
    )
    role_tags: list[RoleTag] = Field(default_factory=list)
    model_tier: ModelTier = Field(default=ModelTier.LOCAL)
    project_scope: list[str] = Field(
        default_factory=list,
        description="Empty list = visible to all projects; otherwise restricted",
    )
    excluded: bool = Field(
        default=False,
        description="True for recency-bound personas (China platforms, ASO, Trend Researcher)",
    )


class CouncilQuery(BaseModel):
    """A single council request from a user or upstream agent."""

    query: str
    project: str = Field(..., description="Tenant boundary — Saido / ParryAI / Flowtate / etc.")
    personas: Optional[list[str]] = Field(
        default=None, description="Manual override; None = router selects"
    )
    n_personas: int = Field(default=5, ge=1, le=12)
    debate: bool = Field(default=False)
    synthesis_mode: SynthesisMode = Field(default=SynthesisMode.LOCAL)
    extra_context: Optional[str] = Field(
        default=None, description="Optional caller-provided context prepended to the user prompt"
    )
    request_id: Optional[str] = None


class PersonaResponse(BaseModel):
    """A single persona's response in round 1 or round 2."""

    persona_name: str
    role_tag: Optional[RoleTag] = None
    model_used: str
    tier: ModelTier
    response: str
    retrieval_notes: list[str] = Field(
        default_factory=list, description="SmartRAG note IDs surfaced to this persona"
    )
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    error: Optional[str] = None


class CouncilSynthesis(BaseModel):
    """Final synthesis emitted by the synthesizer over round 1 (and optional round 2)."""

    consensus: list[str]
    divergence: list[str]
    recommendation: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    dissenting_personas: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)


class CouncilResult(BaseModel):
    """Complete result of a council query, ready for serialization or write-back."""

    query: CouncilQuery
    personas_consulted: list[str]
    round1: list[PersonaResponse]
    round2: list[PersonaResponse] = Field(default_factory=list)
    synthesis: CouncilSynthesis
    total_latency_ms: int
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
