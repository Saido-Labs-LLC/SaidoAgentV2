# Council — Usage Guide

The Council module fans a single query across N expert personas in parallel,
optionally runs a debate round where each persona sees the others'
responses, and synthesizes a structured recommendation with consensus,
divergence, confidence, and dissent surfaced explicitly.

Local-first via vLLM (Qwen 2.5 14B by default). Cloud synthesis (Claude)
is available via flag for high-stakes calls.

---

## Quickstart (Python SDK)

```python
from saido_agent.council import Council

council = Council()  # auto-detects vLLM at $SAIDO_LOCAL_LLM_URL

result = council.ask(
    "Should we shard the gateway events table by tenant_id or by created_at?",
    project="saido",
    n_personas=4,
)

print(result.synthesis.recommendation)
print("confidence:", result.synthesis.confidence)
print("dissent:", result.synthesis.dissenting_personas)

for r in result.round1:
    print(f"\n--- {r.persona_name} ({r.role_tag}) ---")
    print(r.response)
```

For use inside an existing event loop (FastAPI, Jupyter with `await`):

```python
result = await council.ask_async(
    "Threat-model the new auth flow",
    project="parryai",
    debate=True,
    synthesis_mode="cloud",  # high-stakes — use Claude for synthesis
)
```

---

## Quickstart (REST)

```bash
curl -X POST http://localhost:8000/v1/council/ask \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "REST or GraphQL for the gateway?",
    "project": "saido",
    "n_personas": 4,
    "debate": true,
    "synthesis_mode": "local"
  }'
```

Response is a serialized `CouncilResult`.

---

## CouncilQuery fields

| Field | Type | Default | Notes |
|---|---|---|---|
| `query` | string | required | The question to fan out |
| `project` | string | required | Tenant boundary; routes only see in-scope personas |
| `personas` | list[str]? | `null` | Manual override; bypasses the router |
| `n_personas` | int | 5 | 1–12 |
| `debate` | bool | `false` | Run round 2 where each persona sees the others |
| `synthesis_mode` | `"local"` \| `"cloud"` | `"local"` | Where to route the synthesizer |
| `extra_context` | string? | `null` | Prepended to every persona's prompt |
| `request_id` | string? | `null` | Optional caller ID for tracing |

---

## Persona authoring

Personas live as `<name>.md` files under
`saido_agent/council/personas/` (or any directory passed as `persona_dir`).
Each file is YAML frontmatter + a system prompt body.

```markdown
---
display_name: Security Engineer
description: Application security expert focused on threat modeling, secure
  code review, OWASP Top 10, auth and authorization design, and exploit-class
  vulnerability assessment.
role_tags:
  - security
model_tier: local        # local | cloud | auto
project_scope: []        # [] = all projects; ["saido"] = restricted
excluded: false          # true filters from default pool (recency-bound)
---
You are a senior application security engineer reviewing a software design
or implementation question.

Your perspective:
- Threat-model first.
- Apply the principle of least privilege ruthlessly.
- ...

Output format:
1. ...
```

### Frontmatter fields

| Field | Required | Notes |
|---|---|---|
| `display_name` | yes | Human-readable name; shown in synthesis |
| `description` | yes | One-line summary used by the router for similarity |
| `role_tags` | yes | List of `RoleTag` enum values; used for keyword boosting |
| `model_tier` | no | `local` (default), `cloud`, or `auto` (prefer local, fall back) |
| `project_scope` | no | Empty = global; non-empty = hard restriction |
| `excluded` | no | `true` filters from default pool. Use for recency-bound personas |

### Persona writing principles

1. **Make the perspective concrete.** "You are a senior architect" is weak.
   "You think in contracts, failure modes, and blast radius" is strong.
2. **Force a position.** Personas that hedge are dead weight. Each should
   have a worldview the others can disagree with.
3. **Demand specificity.** Bake the output format into the system prompt.
   Personas that emit prose without structure dilute the synthesis.
4. **Acknowledge limits.** A persona that admits "I'd need to see the
   actual read/write ratio in production" produces better synthesis than
   one that confabulates a number.
5. **Keep length proportional to the role.** Adversarial roles
   (devil-advocate) are short and sharp. Architecture roles
   (backend-architect) are longer because they cover more risk classes.

### Recency-bound personas

Some persona archetypes from the broader agent ecosystem (China-platform
specialists, ASO experts, trend researchers) require recent platform-and-cultural
knowledge that local 7B–14B models hallucinate badly. Mark them
`excluded: true`. They are filtered from the default pool but available
via:

```python
result = council.ask(query, personas=["app-store-optimizer"])
# manual override bypasses the excluded filter
```

Or:

```python
registry.list_for_project("saido", include_excluded=True)
```

For these personas, prefer `model_tier: cloud` — the recency-bound
knowledge needs frontier models.

---

## The router

`PersonaRouter.select(query)` picks N personas using this precedence:

1. **Manual override.** If `query.personas` is set, return those (in order)
   up to `n_personas`. No scoring.
2. **Tag-keyword boost.** For each persona, score = number of `role_tags`
   that match keywords in the query (security, performance, etc.).
3. **Embedding similarity.** Optional. If an embedder is wired (see
   `EmbedderFn`), add a cosine score on `(query, persona.description)`.
4. **Lexical fallback.** When no embedder is present, add a token-overlap
   score between query and persona description.

Filter: `project_scope` must include `query.project` (or be empty);
`excluded=true` removed unless overridden.

Top-K by score wins.

### Wiring an embedder

```python
from sentence_transformers import SentenceTransformer

model = SentenceTransformer("BAAI/bge-small-en-v1.5")

def embedder(query: str, description: str) -> float:
    qv, dv = model.encode([query, description])
    return float((qv @ dv) / (1e-9 + (qv @ qv) ** 0.5 * (dv @ dv) ** 0.5))

from saido_agent.council import Council
council = Council(embedder=embedder)
```

---

## Debate mode

```python
result = council.ask(query, project="saido", debate=True)
```

Round 1: each persona answers independently.
Round 2: each persona sees the others' round-1 responses and is asked to
defend or revise.

Synthesis incorporates both rounds. Stronger criticisms surface; positions
that change after exposure to others are flagged.

Debate doubles latency and cost. Use it for high-stakes decisions, not
quick lookups.

---

## Synthesis modes

| Mode | Default | Cost | Quality | When |
|---|---|---|---|---|
| `local` | yes | free | good | Default; vLLM Qwen 14B handles most cases |
| `cloud` | no | metered | best | High-stakes architecture or compliance decisions |

```python
result = council.ask(
    "Compliance review of the new audit log",
    project="parryai",
    synthesis_mode="cloud",
)
```

The synthesizer routes to whichever client is configured for the chosen
mode. If the requested mode's client is unavailable, it falls back to the
other tier rather than failing.

---

## Output schema

`CouncilResult` is a Pydantic model. Key fields:

```python
result.personas_consulted  # list[str]
result.round1              # list[PersonaResponse]
result.round2              # list[PersonaResponse]  (empty unless debate=True)
result.synthesis           # CouncilSynthesis
result.synthesis.consensus            # list[str]  bullet points of agreement
result.synthesis.divergence           # list[str]  material disagreements
result.synthesis.recommendation       # 1–3 sentences
result.synthesis.confidence           # 0.0–1.0
result.synthesis.dissenting_personas  # list[str]
result.synthesis.citations            # list[str]
result.total_latency_ms
result.total_tokens_in / total_tokens_out
```

Build programmatic gates on the synthesis:

```python
if result.synthesis.confidence < 0.6 or result.synthesis.dissenting_personas:
    print("Recommend a debate round before deciding")
elif result.synthesis.confidence > 0.85:
    print(f"Proceed: {result.synthesis.recommendation}")
```

---

## vLLM tuning

Recommended `vllm serve` args for an RTX 5080 (16 GB) running Qwen 2.5 14B:

```bash
vllm serve Qwen/Qwen2.5-14B-Instruct-AWQ \
  --enable-prefix-caching \
  --max-model-len 8192 \
  --gpu-memory-utilization 0.92 \
  --max-num-seqs 6 \
  --quantization awq \
  --port 8000
```

| Flag | Why |
|---|---|
| `--enable-prefix-caching` | Persona system prompts (~500–8000 tokens) cached after first call. Critical for council fan-out economics. |
| `--max-num-seqs 6` | Realistic concurrency on this hardware; matches the council's typical N=4–6. |
| `--max-model-len 8192` | Fits system prompt + retrieved context + query + output. |
| `--quantization awq` | 14B AWQ fits in ~9 GB with KV cache headroom. |

For the smaller-faster lane (high fan-out scenarios), Qwen 2.5 7B at Q4 lets
you run 8–10 concurrent streams.

---

## Concurrency guarantee

A keystone test in `tests/test_council.py::test_six_personas_run_concurrently`
asserts that 6 parallel persona calls finish in less than 2× a single call.
If that test regresses, the SaidoAgent SDK is serializing somewhere — fix
that BEFORE accepting the regression. The whole council architecture rests
on this.

---

## What ships in the seed pool

Out of the box, four personas:

| Persona | Tags | Tier | Role |
|---|---|---|---|
| `security-engineer` | security | local | Threat modeling, OWASP, exploit-class detail |
| `backend-architect` | architecture, maintainability, dx, security | local | System design, contracts, failure modes, architectural security |
| `devil-advocate` | devil | local | Adversarial review, hidden-assumption surfacing |
| `scalability-architect` | scalability, performance | local | Binding constraints, scaling cost surface |

Add more by dropping `<name>.md` files into the personas directory. The
registry auto-loads them on next instantiation.

---

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
