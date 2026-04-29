"""Council module — persona router.

Picks N of M personas for a query. Selection precedence:

1. **Manual override** — ``CouncilQuery.personas`` listed explicitly.
2. **Tag boost** — query keywords match the persona's ``role_tags``.
3. **Embedding similarity** — cosine over persona descriptions (optional;
   wired in Phase 3 via sentence-transformers).
4. **Lexical fallback** — token overlap when no embedder is available.

The router never raises; an empty result means no personas matched.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

from .registry import PersonaRegistry
from .schemas import CouncilQuery, PersonaConfig, RoleTag

_TAG_KEYWORDS: dict[RoleTag, set[str]] = {
    RoleTag.SECURITY: {
        "auth", "security", "vulnerability", "csrf", "xss", "sql injection",
        "rbac", "owasp", "secret", "credential", "encryption",
    },
    RoleTag.PERFORMANCE: {
        "performance", "latency", "throughput", "slow", "optimize", "optimise",
        "cache", "n+1", "bottleneck", "profiling",
    },
    RoleTag.MAINTAINABILITY: {
        "maintain", "refactor", "tech debt", "readability", "cleanup", "legacy",
    },
    RoleTag.SIMPLICITY: {
        "simple", "complexity", "over-engineer", "minimal", "yagni",
    },
    RoleTag.SCALABILITY: {
        "scale", "scaling", "load", "concurrent", "horizontal", "shard",
        "partition", "distributed",
    },
    RoleTag.DX: {
        "developer experience", "api", "ergonomic", "sdk", "interface", "dx",
    },
    RoleTag.COMPLIANCE: {
        "gdpr", "compliance", "audit", "soc2", "hipaa", "pci", "regulation",
    },
    RoleTag.ARCHITECTURE: {
        "architecture", "design", "structure", "pattern", "system design",
    },
    RoleTag.DEVIL: {
        "challenge", "assumption", "alternative", "tradeoff", "trade-off",
    },
}

# Embedder is anything that produces a similarity score in [0, 1] given (query, description).
EmbedderFn = Callable[[str, str], float]


class PersonaRouter:
    """Selects which personas to invoke for a council query."""

    def __init__(
        self, registry: PersonaRegistry, embedder: Optional[EmbedderFn] = None
    ):
        self.registry = registry
        self.embedder = embedder

    def select(self, query: CouncilQuery) -> list[PersonaConfig]:
        if query.personas:
            picked = [self.registry.get(name) for name in query.personas]
            return [p for p in picked if p is not None][: query.n_personas]

        candidates = self.registry.list_for_project(query.project)
        if not candidates:
            return []

        query_lower = query.query.lower()
        boosted = self._boosted_tags(query_lower)

        scored: list[tuple[float, PersonaConfig]] = []
        for cfg in candidates:
            score = float(sum(1 for tag in cfg.role_tags if tag in boosted))
            if self.embedder is not None:
                score += self.embedder(query.query, cfg.description)
            else:
                score += self._lexical_score(query_lower, cfg)
            scored.append((score, cfg))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [cfg for _, cfg in scored[: query.n_personas]]

    @staticmethod
    def _boosted_tags(query_lower: str) -> set[RoleTag]:
        boosted: set[RoleTag] = set()
        for tag, keywords in _TAG_KEYWORDS.items():
            if any(kw in query_lower for kw in keywords):
                boosted.add(tag)
        return boosted

    @staticmethod
    def _lexical_score(query_lower: str, cfg: PersonaConfig) -> float:
        query_tokens = set(re.findall(r"\w+", query_lower))
        desc_tokens = set(re.findall(r"\w+", cfg.description.lower()))
        if not desc_tokens:
            return 0.0
        return len(query_tokens & desc_tokens) / max(len(desc_tokens), 1)
