"""Council module — synthesizer.

Produces a structured :class:`CouncilSynthesis` from round-1 (and optional
round-2) persona responses. Routes to a local LLM (default) or a cloud LLM
when ``SynthesisMode.CLOUD`` is requested. Falls back gracefully if no
client is configured or the LLM call fails.

The synthesizer expects JSON output. If parsing fails, the raw text is
surfaced as the recommendation with reduced confidence so the caller can
still display partial results.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

import json
from typing import Callable, Optional

from .schemas import (
    CouncilQuery,
    CouncilSynthesis,
    PersonaResponse,
    SynthesisMode,
)

LLMClient = Callable[[str, str], str]
"""Callable signature: (system_prompt, user_prompt) -> response_text."""


SYNTHESIS_SYSTEM_PROMPT = """You are a synthesis engine for a multi-perspective council of expert personas.

Your job is to read each persona's response to a query and produce a structured synthesis.

Output ONLY a single JSON object matching this schema (no prose, no code fences, no commentary):

{
  "consensus": [string],            // bullets where multiple personas agree
  "divergence": [string],           // bullets where personas materially disagree
  "recommendation": string,         // the unified recommendation, 1-3 sentences
  "confidence": number,             // 0.0 to 1.0
  "dissenting_personas": [string],  // names of personas holding minority views
  "citations": [string]             // specific evidence, sources, or note IDs mentioned
}

Use persona names exactly as labeled. Be concise. Do not invent claims that no persona made.
"""


def build_synthesis_prompt(
    query: CouncilQuery,
    round1: list[PersonaResponse],
    round2: list[PersonaResponse],
) -> str:
    """Compose the user-side prompt the synthesizer LLM receives."""
    parts = [f"# Query\n{query.query}"]
    if query.extra_context:
        parts.append(f"\n# Context\n{query.extra_context}")

    parts.append("\n# Round 1 Responses")
    for r in round1:
        role = r.role_tag.value if r.role_tag else "general"
        body = r.response if not r.error else f"(error: {r.error})"
        parts.append(f"\n## {r.persona_name} ({role})\n{body}")

    if round2:
        parts.append("\n\n# Round 2 Rebuttals")
        for r in round2:
            role = r.role_tag.value if r.role_tag else "general"
            body = r.response if not r.error else f"(error: {r.error})"
            parts.append(f"\n## {r.persona_name} ({role})\n{body}")

    parts.append("\n\nReturn the JSON synthesis now.")
    return "\n".join(parts)


def parse_synthesis(text: str) -> CouncilSynthesis:
    """Parse the LLM's JSON output. Falls back gracefully on malformed output."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.split("\n")
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    try:
        data = json.loads(cleaned)
        return CouncilSynthesis.model_validate(data)
    except Exception:
        truncated = text[:500] + ("..." if len(text) > 500 else "")
        return CouncilSynthesis(
            consensus=[],
            divergence=[],
            recommendation=truncated or "Synthesizer returned no parseable output.",
            confidence=0.3,
        )


class Synthesizer:
    """Routes synthesis to local or cloud LLM and parses structured output.

    Use as a ``SynthesizeFn`` — instances are callable on
    ``(query, round1, round2) -> CouncilSynthesis``.
    """

    def __init__(
        self,
        local_client: Optional[LLMClient] = None,
        cloud_client: Optional[LLMClient] = None,
    ):
        self.local_client = local_client
        self.cloud_client = cloud_client

    def __call__(
        self,
        query: CouncilQuery,
        round1: list[PersonaResponse],
        round2: list[PersonaResponse],
    ) -> CouncilSynthesis:
        client = self._pick_client(query.synthesis_mode)
        if client is None:
            return self._no_client_fallback(round1, round2)

        user_prompt = build_synthesis_prompt(query, round1, round2)
        try:
            text = client(SYNTHESIS_SYSTEM_PROMPT, user_prompt)
        except Exception as exc:
            return CouncilSynthesis(
                consensus=[],
                divergence=[],
                recommendation=(
                    f"Synthesis failed: {type(exc).__name__}: {exc}. "
                    "Inspect persona responses directly."
                ),
                confidence=0.0,
            )

        return parse_synthesis(text)

    def _pick_client(self, mode: SynthesisMode) -> Optional[LLMClient]:
        if mode == SynthesisMode.LOCAL:
            return self.local_client or self.cloud_client
        return self.cloud_client or self.local_client

    @staticmethod
    def _no_client_fallback(
        round1: list[PersonaResponse],
        round2: list[PersonaResponse],
    ) -> CouncilSynthesis:
        msg = f"No synthesis client configured. Round 1 produced {len(round1)} responses."
        if round2:
            msg += f" Round 2 produced {len(round2)} rebuttals."
        return CouncilSynthesis(
            consensus=[],
            divergence=[],
            recommendation=msg,
            confidence=0.0,
        )
