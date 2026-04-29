"""Council module — runtime bindings.

Bridges :class:`PersonaConfig` instances to actual LLM calls. Provides:

- :func:`make_local_client`: OpenAI-compatible client (vLLM / Ollama / LM Studio).
- :func:`make_cloud_client`: Anthropic Claude client.
- :class:`PersonaRunner`: a callable that runs a single persona's prompt
  against the appropriate tier and returns a :class:`PersonaResponse`.

Per the V2 concurrency audit, the underlying SDKs are sync, lock-free, and
release the GIL during HTTP wait — so wrapping ``PersonaRunner`` in
``asyncio.to_thread`` (as the orchestrator does) yields true I/O parallelism
against vLLM continuous batching.

Both client constructors return ``None`` if the corresponding SDK or API
key is missing — callers fall back gracefully.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

import os
import time
from typing import Callable, Optional

from .schemas import ModelTier, PersonaConfig, PersonaResponse

LLMClient = Callable[[str, str], str]


def make_local_client(
    base_url: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    timeout: float = 120.0,
    temperature: float = 0.4,
    max_tokens: int = 1024,
) -> Optional[LLMClient]:
    """Construct an LLMClient against an OpenAI-compatible endpoint.

    Defaults (overridable via env):
      - ``SAIDO_LOCAL_LLM_URL``  → ``http://localhost:8000/v1`` (vLLM default)
      - ``SAIDO_LOCAL_LLM_MODEL`` → ``Qwen/Qwen2.5-14B-Instruct-AWQ``
      - ``SAIDO_LOCAL_LLM_KEY``   → ``EMPTY`` (vLLM ignores)

    Returns ``None`` if the ``openai`` package is unavailable.
    """
    try:
        from openai import OpenAI
    except ImportError:
        return None

    base_url = base_url or os.environ.get("SAIDO_LOCAL_LLM_URL", "http://localhost:8000/v1")
    model = model or os.environ.get(
        "SAIDO_LOCAL_LLM_MODEL", "Qwen/Qwen2.5-14B-Instruct-AWQ"
    )
    api_key = api_key or os.environ.get("SAIDO_LOCAL_LLM_KEY", "EMPTY")

    client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout)

    def call(system: str, user: str) -> str:
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return resp.choices[0].message.content or ""

    return call


def make_cloud_client(
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    timeout: float = 120.0,
    max_tokens: int = 2048,
) -> Optional[LLMClient]:
    """Construct an LLMClient against Anthropic Claude.

    Defaults (overridable via env):
      - ``ANTHROPIC_API_KEY`` (required; client returns None if absent)
      - ``SAIDO_CLOUD_LLM_MODEL`` → ``claude-sonnet-4-6``

    Returns ``None`` if the ``anthropic`` package is unavailable or no API key
    is configured.
    """
    try:
        from anthropic import Anthropic
    except ImportError:
        return None

    api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    model = model or os.environ.get("SAIDO_CLOUD_LLM_MODEL", "claude-sonnet-4-6")
    client = Anthropic(api_key=api_key, timeout=timeout)

    def call(system: str, user: str) -> str:
        resp = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text_parts: list[str] = []
        for block in resp.content:
            text = getattr(block, "text", None)
            if text is not None:
                text_parts.append(text)
        return "".join(text_parts)

    return call


class PersonaRunner:
    """Runs a single persona's prompt against its configured tier.

    Use as a ``PersonaRunFn`` — instances are callable on
    ``(persona, user_prompt, debate_context) -> PersonaResponse``.

    Tier resolution:
      - ``persona.model_tier == LOCAL`` → use local_client (no fallback).
      - ``persona.model_tier == CLOUD`` → use cloud_client (no fallback).
      - ``persona.model_tier == AUTO``  → prefer local, fall back to cloud.

    Returns a :class:`PersonaResponse` with ``error`` set rather than raising,
    so partial fan-out results remain usable.
    """

    def __init__(
        self,
        local_client: Optional[LLMClient] = None,
        cloud_client: Optional[LLMClient] = None,
        local_model_label: str = "qwen-2.5-14b-local",
        cloud_model_label: str = "claude-cloud",
    ):
        self.local_client = local_client
        self.cloud_client = cloud_client
        self.local_model_label = local_model_label
        self.cloud_model_label = cloud_model_label

    def __call__(
        self,
        persona: PersonaConfig,
        user_prompt: str,
        debate_context: str,
    ) -> PersonaResponse:
        start = time.perf_counter()
        client, tier, model_label = self._pick(persona)

        primary_role = persona.role_tags[0] if persona.role_tags else None
        if client is None:
            return PersonaResponse(
                persona_name=persona.name,
                role_tag=primary_role,
                model_used="(no client)",
                tier=tier,
                response="",
                error=f"No LLM client available for tier={tier.value}",
                latency_ms=int((time.perf_counter() - start) * 1000),
            )

        composed = self._compose_prompt(user_prompt, debate_context)
        try:
            text = client(persona.system_prompt, composed)
        except Exception as exc:
            return PersonaResponse(
                persona_name=persona.name,
                role_tag=primary_role,
                model_used=model_label,
                tier=tier,
                response="",
                error=f"LLM call failed: {type(exc).__name__}: {exc}",
                latency_ms=int((time.perf_counter() - start) * 1000),
            )

        return PersonaResponse(
            persona_name=persona.name,
            role_tag=primary_role,
            model_used=model_label,
            tier=tier,
            response=text,
            latency_ms=int((time.perf_counter() - start) * 1000),
        )

    def _pick(
        self, persona: PersonaConfig
    ) -> tuple[Optional[LLMClient], ModelTier, str]:
        if persona.model_tier == ModelTier.CLOUD:
            return self.cloud_client, ModelTier.CLOUD, self.cloud_model_label
        if persona.model_tier == ModelTier.LOCAL:
            return self.local_client, ModelTier.LOCAL, self.local_model_label
        # AUTO: prefer local
        if self.local_client is not None:
            return self.local_client, ModelTier.LOCAL, self.local_model_label
        return self.cloud_client, ModelTier.CLOUD, self.cloud_model_label

    @staticmethod
    def _compose_prompt(user_prompt: str, debate_context: str) -> str:
        if not debate_context:
            return user_prompt
        return f"{debate_context}\n\n---\n\n{user_prompt}"
