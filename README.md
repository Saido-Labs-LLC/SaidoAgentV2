# Saido Agent V2

**Knowledge-compounding AI agent platform with multi-perspective Council and persistent MCP memory.**

By [Saido Labs LLC](https://saidolabs.com).

V2 builds on the V1 [SaidoAgent](https://github.com/SaidoLabsLLC/SaidoAgent) platform (knowledge engine, LLM routing, voice SDK, REST API, plugin marketplace) and adds two capabilities:

1. **Council** — multi-perspective fan-out across N expert personas with structured synthesis, optional debate rounds, and confidence/dissent surfaced explicitly. Local-first via vLLM; cloud synthesis (Claude) via flag.
2. **MCP memory server** — exposes the knowledge engine to MCP-aware hosts (Claude Code, Cursor, Continue, custom hosts) for persistent, cited, on-demand memory recall across sessions and projects.

> Every interaction makes it smarter. Every council decision is cited. Every persistent memory is project-isolated. No throwaway conversations.

---

## What's in the box

### V1 platform (inherited, unchanged)

- **Ingest anything** — markdown, PDF, code, URLs, web clips, MCP tool outputs
- **Knowledge wiki** — LLM-enriched articles with backlinks, concepts, categories
- **Grounded Q&A with citations** — every answer cites specific articles
- **Local-first LLM routing** — Ollama / vLLM / OpenAI-compat by default; multi-provider (Anthropic, OpenAI, Gemini, DeepSeek, LM Studio) per-task
- **Cost tracking** — per-provider token usage and savings vs. all-cloud
- **Voice SDK** — STT/TTS/VAD pipeline (FasterWhisper, Kokoro, Piper, Edge-TTS, ElevenLabs)
- **REST API + Web UI** — FastAPI with SSE streaming, JWT/RBAC auth, multi-tenant teams, Stripe billing
- **Plugin marketplace** — Ed25519-signed plugins with import sandboxing
- **Security-hardened** — path sandboxing, shell injection prevention, OS keyring secrets, SSRF protection, regex-DoS prevention

### V2 additions (this repository)

- **Council module** (`saido_agent/council/`) — fan-out, debate, synthesis with consensus / divergence / confidence / dissent
- **MCP memory server** (`saido_agent/mcp/server/`) — stdio MCP server exposing `memory.search`, `memory.recall`, `memory.cite`, `memory.write`
- **Per-project tenant isolation** — memory and council are partitioned by `project` (Saido / ParryAI / Flowtate / etc.) at the storage and registry layers
- **vLLM continuous-batching support** — `asyncio.gather` + `asyncio.to_thread` against the existing sync SDKs, verified to deliver true I/O parallelism by a keystone concurrency test
- **V2 sidecar stubs** — the MCP server can switch from in-process to a long-lived FastAPI backend with one env var when the sidecar deployment lands

---

## Quickstart

```bash
# Clone and install (with MCP extras)
git clone https://github.com/Saido-Labs-LLC/SaidoAgentV2.git
cd SaidoAgentV2
pip install -e '.[mcp]'

# Ensure a local LLM is running (vLLM recommended)
vllm serve Qwen/Qwen2.5-14B-Instruct-AWQ \
  --enable-prefix-caching --max-num-seqs 6 \
  --quantization awq --port 8000

# (Optional) Cloud synthesis fallback
export ANTHROPIC_API_KEY="..."
```

### Council via Python SDK

```python
from saido_agent.council import Council

council = Council()  # auto-detects vLLM at $SAIDO_LOCAL_LLM_URL

result = council.ask(
    "Should we shard the gateway events table by tenant_id or by created_at?",
    project="saido",
    n_personas=4,
    debate=True,
)

print(result.synthesis.recommendation)
print("confidence:", result.synthesis.confidence)
print("dissent:", result.synthesis.dissenting_personas)
```

### Council via REST

```bash
curl -X POST http://localhost:8000/v1/council/ask \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "REST or GraphQL for the gateway?",
    "project": "saido",
    "n_personas": 4,
    "debate": true
  }'
```

### MCP memory server (Claude Code wiring)

```bash
# 1. Memory root (per-project subdirs)
mkdir -p ~/.saido/memory/{saido,parryai,flowtate,shared}

# 2. Wire into Claude Code (~/.claude.json)
```

```json
{
  "mcpServers": {
    "saido-memory": {
      "command": "saido-memory-mcp",
      "env": {"SAIDO_MEMORY_ROOT": "C:\\Users\\jcapa\\.saido\\memory"}
    }
  }
}
```

Restart your MCP host. Four tools become available: `memory.search`, `memory.recall`, `memory.cite`, `memory.write`.

For the full setup guide including the **three mechanisms that kill cross-project hallucination** (retrieval grounding, citation requirement, empty-result reflex), see [docs/MCP_SETUP.md](docs/MCP_SETUP.md).

---

## REST API surface (V2 additions)

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/council/ask` | Multi-perspective fan-out + synthesis (body = `CouncilQuery`) |
| `POST` | `/v1/memory/search` | Search a project's memory |
| `POST` | `/v1/memory/recall` | Wider-net recall on a topic |
| `GET` | `/v1/memory/cite` | Fetch a specific note by ID |
| `POST` | `/v1/memory/write` | Append a memory note |

V1 routes (`/v1/query`, `/v1/ingest`, `/v1/documents`, etc.) are unchanged.

---

## Configuration

| Variable | Default | Used by |
|---|---|---|
| `SAIDO_LOCAL_LLM_URL` | `http://localhost:8000/v1` | Council runtime + synthesizer |
| `SAIDO_LOCAL_LLM_MODEL` | `Qwen/Qwen2.5-14B-Instruct-AWQ` | Council runtime + synthesizer |
| `SAIDO_LOCAL_LLM_KEY` | `EMPTY` | OpenAI SDK placeholder for vLLM |
| `SAIDO_CLOUD_LLM_MODEL` | `claude-sonnet-4-6` | Council cloud synthesizer |
| `ANTHROPIC_API_KEY` | (none) | Enables cloud client |
| `SAIDO_MEMORY_ROOT` | `~/.saido/memory` | MCP server, REST memory routes |
| `SAIDO_MEMORY_BACKEND` | `embedded` | MCP server backend selector |
| `SAIDO_MEMORY_API_URL` | `http://localhost:8000` | V2 sidecar (when `=remote`) |
| `SAIDO_MEMORY_API_KEY` | (none) | V2 sidecar bearer token |

---

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — system shape, data flows, tenant model, deployment options
- [docs/COUNCIL.md](docs/COUNCIL.md) — council usage, persona authoring, routing, debate, synthesis modes, vLLM tuning
- [docs/MCP_SETUP.md](docs/MCP_SETUP.md) — MCP wiring, hallucination prevention pattern, seeding the corpus, troubleshooting

V1 deployment, security audit, and infrastructure docs continue to live alongside these under `docs/`.

---

## Tests

The keystone test for the V2 architecture is in `tests/test_council.py`:

```bash
pytest tests/test_council.py -v
```

Critical assertion: `test_six_personas_run_concurrently` confirms 6 parallel persona calls complete in < 2× a single-call wall-clock. If this regresses, SaidoAgent's SDK is serializing somewhere — fix that BEFORE accepting the regression. The whole council architecture rests on this.

---

## Project stats

| Metric | V1 | V2 (delta) |
|---|---|---|
| Python source | 25,580 lines / 85 files | + ~1,500 lines / 9 files |
| Test suite | 1,276 tests | + 17 council tests (concurrency-verified) |
| Frontend | 19 React/TypeScript files | unchanged |
| Security audits | 4 phases, 23 findings, all resolved | inherited |

---

## License

Dual-licensed. See [LICENSE](LICENSE) for full terms.

- **Upstream code** (forked from nano-claude-code by SafeRL-Lab) — Apache License 2.0
- **Saido Labs additions** (V1 platform + V2 council + V2 MCP server) — proprietary with open-source access. Free for personal and non-commercial use. **Commercial use requires a paid license.**
- **SmartRAG dependency** — separate Saido Labs product, also dual-licensed. Commercial use requires its own license.

For commercial licensing: **jesse@saidolabs.com**

See [NOTICE](NOTICE) for full attribution and third-party notices.

---

Built by **Saido Labs LLC**. All rights reserved.
