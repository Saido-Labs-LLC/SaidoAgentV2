# Saido Agent V2 — Architecture

This document describes the V2 build. For the V1 platform (knowledge engine,
LLM routing, voice SDK, REST API, plugin marketplace) the relevant docs live
alongside this file under `docs/`.

V2 adds two capabilities on top of the V1 platform:

1. **Council** — multi-perspective fan-out across N personas with synthesis.
2. **MCP memory server** — exposes persistent, cited memory to MCP clients
   (Claude Code, Cursor, Continue, anything that speaks MCP).

Everything else from V1 is unchanged.

---

## High-level shape

```
                                 ┌────────────────────────────┐
                                 │   MCP clients              │
                                 │   (Claude Code, Cursor,    │
                                 │    Continue, custom hosts) │
                                 └──────────────┬─────────────┘
                                                │ stdio / MCP protocol
                                                ▼
┌──────────────────────────────────────────────────────────────────────────┐
│                         Saido Agent V2 process                           │
│                                                                          │
│  ┌──────────────────┐    ┌──────────────────┐    ┌──────────────────┐    │
│  │  MCP server      │    │  Council         │    │  REST API        │    │
│  │  (stdio JSON-RPC)│    │  orchestrator    │    │  (FastAPI)       │    │
│  │                  │    │                  │    │                  │    │
│  │  memory.search   │    │  Router          │    │  /v1/council/ask │    │
│  │  memory.recall   │    │  Persona Runtime │    │  /v1/memory/*    │    │
│  │  memory.cite     │    │  Synthesizer     │    │  /v1/query       │    │
│  │  memory.write    │    │                  │    │  /v1/ingest      │    │
│  └────────┬─────────┘    └────────┬─────────┘    └────────┬─────────┘    │
│           │                       │                       │              │
│           │                       └─────────┐             │              │
│           ▼                                 ▼             ▼              │
│  ┌──────────────────────────────────────────────────────────────────┐    │
│  │              SaidoAgent V1 platform (unchanged)                  │    │
│  │                                                                  │    │
│  │   Knowledge engine    LLM router (local/cloud)    Cost tracker   │    │
│  │   Plugin marketplace  RBAC + auth                 Voice SDK      │    │
│  └──────────────────────────────────────────────────────────────────┘    │
│           │                                 │             │              │
│           ▼                                 ▼             ▼              │
│  ┌──────────────┐                  ┌────────────────┐                    │
│  │  SmartRAG    │                  │  vLLM / Ollama │                    │
│  │  per project │                  │  OpenAI-compat │                    │
│  │  (markdown)  │                  │  (Qwen 14B)    │                    │
│  └──────────────┘                  └────────┬───────┘                    │
│                                             │                            │
│                                             │ optional                   │
│                                             ▼                            │
│                                    ┌────────────────┐                    │
│                                    │  Anthropic     │                    │
│                                    │  Claude API    │                    │
│                                    │  (cloud flag)  │                    │
│                                    └────────────────┘                    │
└──────────────────────────────────────────────────────────────────────────┘
```

---

## Tenant model

**Project = tenant.** This is the hard partition that makes cross-project
memory bleed impossible.

| Layer | Tenant boundary |
|---|---|
| Memory corpus | Per-project directory under `$SAIDO_MEMORY_ROOT/<project>/` |
| SmartRAG index | One instance per project, isolated cache |
| Council router | `PersonaConfig.project_scope` enforces visibility (empty list = global; non-empty = restricted) |
| API auth | Tenant ID from JWT/API key wraps the request; project field in body scopes the operation |

Sub-namespacing within a tenant is left to the deployment. For single-user
deployments the tenant is implicit (one auth context, multiple projects).
For multi-tenant deployments, prefix project paths with the tenant ID at
the API layer.

---

## Council data flow

A single `POST /v1/council/ask` (or SDK `Council.ask(...)`) call:

```
1. PersonaRouter.select(query)
     ├─ if query.personas != null:  manual override
     ├─ else: tag-keyword boost + embedding/lexical similarity
     └─ filter: project_scope must include query.project (or be empty)
                excluded=true filtered by default

2. CouncilOrchestrator._fan_out(personas, query, prior=[])  [Round 1]
     for each persona, in parallel via asyncio.gather + asyncio.to_thread:
       PersonaRunner(persona, prompt, debate_ctx="")
         ├─ pick LLM client by persona.model_tier (local/cloud/auto)
         ├─ system prompt: persona.system_prompt (vLLM prefix-cached)
         ├─ user prompt: query + extra_context
         └─ return PersonaResponse

3. (optional) CouncilOrchestrator._fan_out(...)               [Round 2 debate]
     same fan-out; debate_ctx = round1 responses by other personas

4. Synthesizer(query, round1, round2)
     ├─ pick client by query.synthesis_mode (LOCAL default, CLOUD opt-in)
     ├─ build synthesis prompt (all responses labeled by persona)
     ├─ LLM call → JSON output → strip code fences → parse
     └─ fallback: surface raw text as recommendation, confidence=0.3

5. Return CouncilResult
     { query, personas_consulted, round1, round2,
       synthesis: { consensus, divergence, recommendation,
                    confidence, dissenting_personas, citations },
       total_latency_ms, total_tokens_in/out, timestamp }
```

### Concurrency

The fan-out uses **`asyncio.gather` + `asyncio.to_thread`** against the
synchronous OpenAI/Anthropic SDKs. Per the V2 concurrency audit, no LLM-path
locks exist in the call chain, and the sync SDKs release the GIL during
HTTP wait, so the threadpool yields true I/O parallelism. vLLM continuous
batching processes the concurrent requests in a single batch.

Wall-clock for N personas ≈ 1.2× a single-persona call when N ≤ vLLM's
configured `--max-num-seqs`.

A keystone test (`tests/test_council.py::test_six_personas_run_concurrently`)
asserts wall-clock < 2× single-call baseline. If this regresses, the
council architecture is invalid.

---

## MCP memory data flow

A `memory.search` call from Claude Code:

```
1. Claude Code spawns MCP server process via stdio
     command: saido-memory-mcp (or python -m saido_agent.mcp.server.server)
     env: SAIDO_MEMORY_ROOT=...

2. JSON-RPC: tools/list   →   declares search/recall/cite/write tools

3. JSON-RPC: tools/call(memory.search, {query, project, k})

4. server.py routes to backend = select_backend()
     ├─ V1 default: EmbeddedMemoryBackend (in-process)
     │   ├─ try: SmartRAG instance for project (cached, lazy-init)
     │   │   └─ rag.query(query) → normalize to MemoryResult[]
     │   └─ fallback: lexical filesystem search across $ROOT/<project>/*.md
     └─ V2 opt-in: RemoteMemoryBackend (proxies to long-lived FastAPI)
                   stub today; wire when sidecar ships

5. JSON-RPC reply: { results: [{ note_id, title, excerpt, score, path }] }
```

### Why per-project SmartRAG instances

Hard tenant isolation. A search in `parryai` cannot return a `saido` note;
the SmartRAG instance for `parryai` only ever sees the `parryai` directory.

### Memory write path

Markdown files with YAML frontmatter at `$ROOT/<project>/<slug>.md`:

```markdown
---
title: "Use PKCE for OAuth public clients"
created: 2026-04-29T00:34:11+00:00
source: mcp
---
PKCE prevents authorization-code interception in public clients (mobile,
SPAs). Required by OAuth 2.1; backwards-compatible with 2.0 servers that
ignore the unknown parameter.
```

After write, the SmartRAG cache for that project is invalidated so the
next search re-instantiates with the new note included.

---

## Deployment shapes

### V1 (today): embedded MCP + colocated FastAPI

```
~/.claude.json
  spawns:  saido-memory-mcp  (one process per Claude Code session)
                │
                ▼
       imports saido_agent + smartrag in-process
                │
                ▼
           ~/.saido/memory/<project>/  (markdown corpus)

(separately, when needed:)
  uvicorn saido_agent.api.server:app  →  REST API + Council + Memory routes
```

Pros: zero infrastructure, runs locally, no service to keep alive.
Cons: each Claude Code session has its own SmartRAG instances; no
shared cache across sessions or across products.

### V2 (planned): sidecar SaidoAgent + thin MCP shim

```
saido-agent-server (long-lived, e.g. uvicorn or systemd unit)
       ▲
       │ HTTP /v1/memory/*
       │
saido-memory-mcp  (per Claude Code session, but stateless)
       ▲
       │ stdio
       │
Claude Code session
```

Activate by setting `SAIDO_MEMORY_BACKEND=remote` and implementing the
`NotImplementedError` methods in `saido_agent/mcp/server/sidecar.py:RemoteMemoryBackend`
against the existing `/v1/memory/*` REST surface. No code changes needed
elsewhere — the contract is locked in by the `MemoryBackend` Protocol.

Pros: shared cache across all consumers (Claude Code + Feastrio + Footura),
one source of truth, central observability and quota enforcement.
Cons: a service to keep alive.

---

## Storage layout

```
$SAIDO_MEMORY_ROOT (default: ~/.saido/memory)
├── saido/                          ← project = tenant boundary
│   ├── auth-pkce.md
│   ├── gateway-graphql.md
│   ├── feedback.db                 ← SmartRAG implicit-feedback DB (WAL)
│   └── ...
├── parryai/
│   ├── threat-model-2026-q1.md
│   └── ...
├── flowtate/
│   └── ...
└── shared/                         ← optional cross-project context
    └── ...

saido_agent/council/personas/       ← packaged seed personas
├── security-engineer.md
├── backend-architect.md
├── devil-advocate.md
└── scalability-architect.md

(at install time, additional personas can be added under any directory and
loaded by passing persona_dir to Council() / build_council())
```

---

## Configuration

| Variable | Default | Used by |
|---|---|---|
| `SAIDO_LOCAL_LLM_URL` | `http://localhost:8000/v1` | Council runtime, synthesizer |
| `SAIDO_LOCAL_LLM_MODEL` | `Qwen/Qwen2.5-14B-Instruct-AWQ` | Council runtime, synthesizer |
| `SAIDO_LOCAL_LLM_KEY` | `EMPTY` | OpenAI SDK placeholder for vLLM |
| `SAIDO_CLOUD_LLM_MODEL` | `claude-sonnet-4-6` | Council cloud synthesizer |
| `ANTHROPIC_API_KEY` | (none) | Enables cloud client |
| `SAIDO_MEMORY_ROOT` | `~/.saido/memory` | MCP server, REST memory |
| `SAIDO_MEMORY_BACKEND` | `embedded` | MCP server backend selector |
| `SAIDO_MEMORY_API_URL` | `http://localhost:8000` | V2 sidecar (when `=remote`) |
| `SAIDO_MEMORY_API_KEY` | (none) | V2 sidecar bearer token |

---

## Where things live

```
saido_agent/
├── council/
│   ├── __init__.py        ← public SDK (Council class)
│   ├── schemas.py         ← Pydantic data contracts
│   ├── registry.py        ← persona loader (.md + frontmatter)
│   ├── router.py          ← persona selection
│   ├── orchestrator.py    ← async fan-out + debate
│   ├── runtime.py         ← LLM client constructors + PersonaRunner
│   ├── synthesis.py       ← synthesizer with local/cloud routing
│   ├── factory.py         ← build_council() convenience
│   └── personas/          ← seed persona definitions
├── mcp/
│   ├── (V1 client code: client.py, ingest_bridge.py, ...)
│   └── server/            ← V2 stdio MCP server
│       ├── __init__.py
│       ├── server.py      ← stdio entry; FastMCP tool registrations
│       ├── tools.py       ← MemoryBackend protocol + EmbeddedMemoryBackend
│       └── sidecar.py     ← V2 RemoteMemoryBackend stubs
├── api/
│   └── routes.py          ← V1 routes + V2 council/memory routes
└── (V1 platform — knowledge, voice, plugins, core, etc.)

tests/
└── test_council.py        ← council module tests including concurrency

docs/
├── ARCHITECTURE.md        ← this file
├── COUNCIL.md             ← council usage guide
└── MCP_SETUP.md           ← MCP wiring guide
```

---

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
