# Saido Agent V2

**Knowledge-compounding AI agent platform with multi-perspective Council and persistent MCP memory.**

By [Saido Labs LLC](https://saidolabs.com).

> This repository is the V2 build of [Saido Agent](https://github.com/SaidoLabsLLC/SaidoAgent), evolving the platform with two major capabilities:
>
> 1. **Council module** — multi-perspective fan-out across N personas with synthesis, debate rounds, and structured output. Local-first via vLLM.
> 2. **MCP memory server** — exposes the SaidoAgent knowledge engine to Claude Code (and any MCP client) for persistent, cited, on-demand memory recall.
>
> V2 is currently under active development. The full README, architecture diagrams, MCP setup guide, and council usage patterns will land in Phase 5 of the build. For the V1 architecture, see the [original SaidoAgent repo](https://github.com/SaidoLabsLLC/SaidoAgent).

---

## Status

| Component | Status |
|---|---|
| V1 SaidoAgent core (knowledge engine, LLM routing, voice, API, plugins) | inherited from V1, stable |
| Council module (`saido_agent/council/`) | Phase 2-3 (in progress) |
| MCP memory server (`saido_agent/mcp/`) | Phase 4 (planned) |
| V1 embedded MCP / V2 sidecar stubs | Phase 4 (planned) |
| Final README, ARCHITECTURE.md, MCP_SETUP.md | Phase 5 (planned) |

## License

Dual-licensed. See [LICENSE](LICENSE) for full terms.

- **Upstream code** (forked from nano-claude-code by SafeRL-Lab) — Apache License 2.0
- **Saido Labs additions** — proprietary with open-source access. Free for personal and non-commercial use. Commercial use requires a paid license.
- **SmartRAG dependency** — separate Saido Labs product, also dual-licensed. Commercial use requires its own license.

For commercial licensing: **jesse@saidolabs.com**

See [NOTICE](NOTICE) for full attribution and third-party notices.

---

Built by **Saido Labs LLC**. All rights reserved.
