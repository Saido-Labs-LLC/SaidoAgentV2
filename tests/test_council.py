"""Tests for the council module — schemas, registry, router, orchestrator,
synthesizer, and the keystone concurrency test.

The concurrency test is the most important assertion in this file: if 6
parallel persona calls do not complete in roughly 1x single-call time, the
SaidoAgent SDK is serializing somewhere and the V2 council architecture is
invalid. Per the V2 audit, sync OpenAI/Anthropic SDKs + ``asyncio.to_thread``
deliver true I/O parallelism via the default uvicorn threadpool.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Optional

import pytest

from saido_agent.council import (
    CouncilOrchestrator,
    CouncilQuery,
    CouncilSynthesis,
    ModelTier,
    PersonaConfig,
    PersonaRegistry,
    PersonaResponse,
    PersonaRouter,
    RoleTag,
    SynthesisMode,
)
from saido_agent.council.synthesis import Synthesizer


# ---------- Fixtures ----------


def _make_persona(
    name: str,
    tags: Optional[list[RoleTag]] = None,
    scope: Optional[list[str]] = None,
    excluded: bool = False,
) -> PersonaConfig:
    return PersonaConfig(
        name=name,
        display_name=name.replace("-", " ").title(),
        description=f"Test persona {name}",
        system_prompt=f"You are the {name} persona. Respond concisely.",
        role_tags=tags or [RoleTag.GENERAL],
        model_tier=ModelTier.LOCAL,
        project_scope=scope or [],
        excluded=excluded,
    )


def _in_memory_registry(personas: list[PersonaConfig]) -> PersonaRegistry:
    reg = PersonaRegistry(Path("/nonexistent"))
    reg._cache = {p.name: p for p in personas}
    reg._loaded = True
    return reg


# ---------- Schema tests ----------


def test_council_query_defaults():
    q = CouncilQuery(query="test", project="saido")
    assert q.synthesis_mode == SynthesisMode.LOCAL
    assert q.debate is False
    assert q.n_personas == 5
    assert q.personas is None


def test_council_synthesis_confidence_validated():
    with pytest.raises(Exception):
        CouncilSynthesis(
            consensus=[], divergence=[], recommendation="x", confidence=1.5
        )


# ---------- Registry tests ----------


def test_registry_filters_excluded_by_default():
    p1 = _make_persona("included")
    p2 = _make_persona("recency-bound", excluded=True)
    reg = _in_memory_registry([p1, p2])

    visible = reg.list_for_project("saido")
    assert {p.name for p in visible} == {"included"}

    all_personas = reg.list_for_project("saido", include_excluded=True)
    assert {p.name for p in all_personas} == {"included", "recency-bound"}


def test_registry_enforces_project_scope():
    p_global = _make_persona("global")
    p_saido = _make_persona("saido-only", scope=["saido"])
    p_parry = _make_persona("parry-only", scope=["parryai"])
    reg = _in_memory_registry([p_global, p_saido, p_parry])

    saido_visible = {p.name for p in reg.list_for_project("saido")}
    assert saido_visible == {"global", "saido-only"}

    parry_visible = {p.name for p in reg.list_for_project("parryai")}
    assert parry_visible == {"global", "parry-only"}


# ---------- Router tests ----------


def test_router_manual_override_takes_precedence():
    p1 = _make_persona("a")
    p2 = _make_persona("b")
    reg = _in_memory_registry([p1, p2])
    router = PersonaRouter(reg)

    q = CouncilQuery(query="anything", project="saido", personas=["b"])
    picked = router.select(q)
    assert [p.name for p in picked] == ["b"]


def test_router_tag_boost_picks_security_for_auth_query():
    p_sec = _make_persona("sec", tags=[RoleTag.SECURITY])
    p_perf = _make_persona("perf", tags=[RoleTag.PERFORMANCE])
    reg = _in_memory_registry([p_sec, p_perf])
    router = PersonaRouter(reg)

    q = CouncilQuery(
        query="How should I implement OAuth auth securely?",
        project="saido",
        n_personas=1,
    )
    picked = router.select(q)
    assert picked[0].name == "sec"


def test_router_returns_empty_when_no_candidates():
    reg = _in_memory_registry([])
    router = PersonaRouter(reg)
    q = CouncilQuery(query="anything", project="saido")
    assert router.select(q) == []


# ---------- Synthesizer tests ----------


def test_synthesizer_fallback_when_no_clients():
    s = Synthesizer(local_client=None, cloud_client=None)
    q = CouncilQuery(query="x", project="saido")
    out = s(q, [], [])
    assert out.confidence == 0.0
    assert "No synthesis client" in out.recommendation


def test_synthesizer_uses_local_by_default():
    calls: list[str] = []

    def local(_sys: str, _usr: str) -> str:
        calls.append("local")
        return '{"consensus":[],"divergence":[],"recommendation":"ok","confidence":0.8}'

    def cloud(_sys: str, _usr: str) -> str:
        calls.append("cloud")
        return "{}"

    s = Synthesizer(local_client=local, cloud_client=cloud)
    q = CouncilQuery(query="x", project="saido", synthesis_mode=SynthesisMode.LOCAL)
    out = s(q, [], [])
    assert calls == ["local"]
    assert out.recommendation == "ok"
    assert out.confidence == 0.8


def test_synthesizer_uses_cloud_when_flagged():
    calls: list[str] = []

    def local(_sys: str, _usr: str) -> str:
        calls.append("local")
        return "{}"

    def cloud(_sys: str, _usr: str) -> str:
        calls.append("cloud")
        return (
            '{"consensus":[],"divergence":[],'
            '"recommendation":"cloud-result","confidence":0.95}'
        )

    s = Synthesizer(local_client=local, cloud_client=cloud)
    q = CouncilQuery(query="x", project="saido", synthesis_mode=SynthesisMode.CLOUD)
    out = s(q, [], [])
    assert calls == ["cloud"]
    assert out.recommendation == "cloud-result"


def test_synthesizer_strips_code_fences():
    def client(_sys: str, _usr: str) -> str:
        return (
            "```json\n"
            '{"consensus":["a"],"divergence":[],"recommendation":"ok","confidence":0.7}\n'
            "```"
        )

    s = Synthesizer(local_client=client)
    q = CouncilQuery(query="x", project="saido")
    out = s(q, [], [])
    assert out.consensus == ["a"]
    assert out.confidence == 0.7


def test_synthesizer_handles_malformed_json_gracefully():
    def client(_sys: str, _usr: str) -> str:
        return "not json at all"

    s = Synthesizer(local_client=client)
    q = CouncilQuery(query="x", project="saido")
    out = s(q, [], [])
    assert out.confidence == 0.3
    assert "not json" in out.recommendation


# ---------- Orchestrator + concurrency ----------


def test_six_personas_run_concurrently():
    """Keystone test: parallel fan-out wall-clock < 2x single-persona baseline.

    If this fails, SaidoAgent's SDK is serializing concurrent calls. The V2
    audit verified this works today via asyncio.to_thread + sync providers.
    """
    personas = [_make_persona(f"p{i}") for i in range(6)]
    reg = _in_memory_registry(personas)
    router = PersonaRouter(reg)

    PERSONA_DELAY = 0.5  # simulated LLM latency per call (seconds)

    def slow_run(
        persona: PersonaConfig, user_prompt: str, debate_ctx: str
    ) -> PersonaResponse:
        time.sleep(PERSONA_DELAY)
        return PersonaResponse(
            persona_name=persona.name,
            model_used="mock",
            tier=ModelTier.LOCAL,
            response=f"response from {persona.name}",
            latency_ms=int(PERSONA_DELAY * 1000),
        )

    def fast_synth(
        _q: CouncilQuery,
        r1: list[PersonaResponse],
        _r2: list[PersonaResponse],
    ) -> CouncilSynthesis:
        return CouncilSynthesis(
            consensus=[r.response for r in r1],
            divergence=[],
            recommendation="ok",
            confidence=0.9,
        )

    orch = CouncilOrchestrator(
        registry=reg,
        router=router,
        run_persona=slow_run,
        synthesize=fast_synth,
    )
    q = CouncilQuery(query="test", project="saido", n_personas=6)

    start = time.perf_counter()
    result = asyncio.run(orch.ask(q))
    elapsed = time.perf_counter() - start

    assert len(result.round1) == 6
    # Sequential would be 6 * PERSONA_DELAY = 3.0s; concurrent should be ~0.5s.
    assert elapsed < 2 * PERSONA_DELAY, (
        f"Fan-out wall-clock {elapsed:.2f}s exceeds 2x single-persona baseline "
        f"({2 * PERSONA_DELAY:.2f}s). asyncio.to_thread is NOT parallelizing — "
        f"investigate locks, GIL contention, or sync code in the call path."
    )


def test_orchestrator_returns_empty_when_no_personas_match():
    reg = _in_memory_registry([])
    router = PersonaRouter(reg)

    def never_called(*_a, **_kw):  # pragma: no cover
        raise AssertionError("run_persona should not be called when no personas match")

    def empty_synth(*_a, **_kw):  # pragma: no cover
        raise AssertionError("synthesize should not be called when no personas match")

    orch = CouncilOrchestrator(
        registry=reg,
        router=router,
        run_persona=never_called,
        synthesize=empty_synth,
    )
    q = CouncilQuery(query="x", project="saido")
    result = asyncio.run(orch.ask(q))
    assert result.personas_consulted == []
    assert result.synthesis.confidence == 0.0
    assert "No personas matched" in result.synthesis.recommendation


def test_orchestrator_runs_debate_round_when_requested():
    p = _make_persona("solo")
    reg = _in_memory_registry([p])
    router = PersonaRouter(reg)

    call_log: list[str] = []

    def run(persona, user_prompt, debate_ctx):
        if debate_ctx:
            call_log.append("round2")
            return PersonaResponse(
                persona_name=persona.name,
                model_used="mock",
                tier=ModelTier.LOCAL,
                response="rebuttal",
            )
        call_log.append("round1")
        return PersonaResponse(
            persona_name=persona.name,
            model_used="mock",
            tier=ModelTier.LOCAL,
            response="initial",
        )

    def synth(_q, r1, r2):
        return CouncilSynthesis(
            consensus=[],
            divergence=[],
            recommendation=f"r1={len(r1)} r2={len(r2)}",
            confidence=0.5,
        )

    orch = CouncilOrchestrator(
        registry=reg, router=router, run_persona=run, synthesize=synth
    )
    q = CouncilQuery(query="x", project="saido", debate=True, n_personas=1)
    result = asyncio.run(orch.ask(q))
    assert call_log == ["round1", "round2"]
    assert len(result.round1) == 1
    assert len(result.round2) == 1
    assert result.synthesis.recommendation == "r1=1 r2=1"


# ---------- Factory wire-up smoke ----------


def test_factory_builds_without_clients():
    from saido_agent.council.factory import build_council

    orch = build_council(auto_clients=False)
    assert orch is not None
    assert orch.registry is not None
    assert orch.router is not None


def test_packaged_persona_loads_from_disk():
    from saido_agent.council.factory import DEFAULT_PERSONA_DIR

    reg = PersonaRegistry(DEFAULT_PERSONA_DIR)
    reg.load_all()
    sec = reg.get("security-engineer")
    assert sec is not None
    assert RoleTag.SECURITY in sec.role_tags
    assert sec.system_prompt.strip().startswith("You are a senior application security")
