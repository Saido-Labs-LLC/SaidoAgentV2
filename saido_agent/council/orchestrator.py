"""Council module — orchestrator.

Coordinates persona selection, parallel fan-out, optional debate round 2,
and synthesis. Fan-out uses ``asyncio.to_thread`` against the existing sync
SaidoAgent SDK so vLLM continuous batching is exercised (the LLM client path
has no locks per the V2 concurrency audit).

Inference and synthesis are injected as callables so the orchestrator stays
testable in isolation. Phase 3 wires the real bindings.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

import asyncio
import time
from typing import Callable

from .registry import PersonaRegistry
from .router import PersonaRouter
from .schemas import (
    CouncilQuery,
    CouncilResult,
    CouncilSynthesis,
    PersonaConfig,
    PersonaResponse,
)

PersonaRunFn = Callable[[PersonaConfig, str, str], PersonaResponse]
"""Signature: (persona, user_prompt, debate_context) -> PersonaResponse"""

SynthesizeFn = Callable[
    [CouncilQuery, list[PersonaResponse], list[PersonaResponse]],
    CouncilSynthesis,
]
"""Signature: (query, round1, round2) -> CouncilSynthesis"""


class CouncilOrchestrator:
    """Runs a CouncilQuery end-to-end."""

    def __init__(
        self,
        registry: PersonaRegistry,
        router: PersonaRouter,
        run_persona: PersonaRunFn,
        synthesize: SynthesizeFn,
    ):
        self.registry = registry
        self.router = router
        self.run_persona = run_persona
        self.synthesize = synthesize

    async def ask(self, query: CouncilQuery) -> CouncilResult:
        start = time.perf_counter()

        personas = self.router.select(query)
        if not personas:
            return self._empty_result(query, start)

        round1 = await self._fan_out(personas, query, prior_responses=[])

        round2: list[PersonaResponse] = []
        if query.debate:
            round2 = await self._fan_out(personas, query, prior_responses=round1)

        synthesis = await asyncio.to_thread(self.synthesize, query, round1, round2)

        total_ms = int((time.perf_counter() - start) * 1000)
        return CouncilResult(
            query=query,
            personas_consulted=[p.name for p in personas],
            round1=round1,
            round2=round2,
            synthesis=synthesis,
            total_latency_ms=total_ms,
            total_tokens_in=sum(r.tokens_in for r in round1 + round2),
            total_tokens_out=sum(r.tokens_out for r in round1 + round2),
        )

    async def _fan_out(
        self,
        personas: list[PersonaConfig],
        query: CouncilQuery,
        prior_responses: list[PersonaResponse],
    ) -> list[PersonaResponse]:
        debate_ctx = self._debate_context(prior_responses)
        user_prompt = self._user_prompt(query)

        tasks = [
            asyncio.to_thread(self.run_persona, persona, user_prompt, debate_ctx)
            for persona in personas
        ]
        return await asyncio.gather(*tasks, return_exceptions=False)

    @staticmethod
    def _user_prompt(query: CouncilQuery) -> str:
        if query.extra_context:
            return f"{query.extra_context}\n\n---\n\n{query.query}"
        return query.query

    @staticmethod
    def _debate_context(prior: list[PersonaResponse]) -> str:
        if not prior:
            return ""
        lines = [
            "Other personas have responded as follows. Defend or revise your prior position:",
            "",
        ]
        for r in prior:
            role = r.role_tag.value if r.role_tag else "general"
            lines.append(f"## {r.persona_name} ({role})")
            lines.append(r.response)
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _empty_result(query: CouncilQuery, start: float) -> CouncilResult:
        synthesis = CouncilSynthesis(
            consensus=[],
            divergence=[],
            recommendation=(
                "No personas matched the query scope. Add personas to the registry "
                "or relax `project_scope`."
            ),
            confidence=0.0,
        )
        return CouncilResult(
            query=query,
            personas_consulted=[],
            round1=[],
            round2=[],
            synthesis=synthesis,
            total_latency_ms=int((time.perf_counter() - start) * 1000),
        )
