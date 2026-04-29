# MCP Memory Server — Setup Guide

This guide wires Saido Agent V2's memory engine into any MCP-aware host
(Claude Code, Cursor, Continue, etc.) so the host can search, recall, cite,
and write persistent project memory across sessions.

The setup solves two recurring pains:

- **Cross-session context loss** — your AI assistant forgets project details
  the moment a session ends.
- **Cross-project hallucination** — your assistant confidently invents facts
  about Project A while you're working on Project B.

The solution is not a longer system prompt. It is a *retrieval surface* the
host can hit on demand, with three behavioral mechanisms that turn confident
hallucination into "let me check" and then "I have no memory of that — tell
me."

---

## Prerequisites

- Python 3.11+
- A Saido Agent V2 install: `pip install -e '.[mcp]'` from the repo root
- (Optional but recommended) a local vLLM or Ollama for the council
- An MCP-aware host (this guide assumes Claude Code; the wiring is the same
  for any host that supports stdio MCP servers)

Verify the console script is on your `PATH`:

```bash
which saido-memory-mcp
# /home/.../bin/saido-memory-mcp  (or %USERPROFILE%\...\Scripts\saido-memory-mcp.exe)
```

If it isn't, your `pip install -e '.[mcp]'` did not complete successfully —
fix that first.

---

## Memory root

The corpus lives in a stable filesystem location, separate from the Saido
Agent install. By default:

| OS | Default `$SAIDO_MEMORY_ROOT` |
|---|---|
| macOS / Linux | `~/.saido/memory` |
| Windows | `C:\Users\<you>\.saido\memory` |

Inside it, **one directory per project** (project = tenant boundary):

```
~/.saido/memory/
├── saido/        ← project: Saido
├── parryai/      ← project: ParryAI
├── flowtate/     ← project: Flowtate
└── shared/       ← cross-project facts (optional convention)
```

Override the root:

```bash
export SAIDO_MEMORY_ROOT=/path/to/your/memory
```

---

## Wiring into Claude Code

Edit `~/.claude.json` (macOS/Linux) or `C:\Users\<you>\.claude.json`
(Windows). Add a `mcpServers` entry:

```json
{
  "mcpServers": {
    "saido-memory": {
      "command": "saido-memory-mcp",
      "env": {
        "SAIDO_MEMORY_ROOT": "C:\\Users\\jcapa\\.saido\\memory"
      }
    }
  }
}
```

If you have other MCP servers configured already, just add `saido-memory`
as another key alongside them — `mcpServers` is a single object.

Restart Claude Code. The host will spawn `saido-memory-mcp` as a subprocess
and route MCP calls over stdio.

### Verifying the wire-up

In a fresh Claude Code session, ask:

> What memory MCP tools are available?

You should see four tools listed:

- `memory.search(query, project, k)`
- `memory.recall(topic, project, k)`
- `memory.cite(note_id, project)`
- `memory.write(content, project, title)`

If the host doesn't list them, see **Troubleshooting** below.

---

## Wiring into other MCP hosts

Any host that supports stdio MCP servers takes a similar config. The two
fields that matter:

- **command** — `saido-memory-mcp` (or absolute path if it's not on `PATH`)
- **env.SAIDO_MEMORY_ROOT** — your corpus root

Hosts that have been confirmed to work with this server: Claude Code,
Cursor, Continue.dev, any custom host using the `mcp` Python SDK.

---

## Three mechanisms that kill hallucination

Wiring the MCP server is necessary but not sufficient. The host also needs
to be *instructed* to use it. Add the following pattern via a system
prompt, custom skill, or project-level instructions:

### 1. Retrieval grounding

> Whenever the conversation touches a Saido Labs project (Saido, ParryAI,
> Flowtate, or any project the user names), call `memory.search` with the
> project name BEFORE answering. Use `memory.recall` if the search slice
> looks too narrow.

### 2. Citation requirement

> Every factual claim about a project MUST include a `[note_id]` reference
> to a memory note that supports it. If no retrieval supports a claim,
> prefix it with `unverified:` so the user knows you are pattern-matching,
> not remembering.

### 3. Empty-result reflex

> If `memory.search` and `memory.recall` BOTH return no results for a
> project-specific question, do NOT answer from training-data patterns.
> Say: "No memory found for X. Tell me, and I'll save it."

These three together turn "Claude confidently makes things up" into "Claude
marks its own confidence." They cost nothing at runtime — every call already
has the same retrieval cost — but they require the *instruction layer*
to enforce them.

---

## Seeding the corpus

A fresh install has empty project directories. Three ways to seed:

**1. Direct file write.** Drop markdown files with YAML frontmatter into
`$SAIDO_MEMORY_ROOT/<project>/`. The MCP server picks them up on the next
search.

```markdown
---
title: "Why we chose Supabase over Firebase for ParryAI"
created: 2026-02-14T18:30:00+00:00
source: manual
tags: [decision, infra]
---
We chose Supabase because (1) Postgres + RLS gave us per-tenant isolation
natively, (2) the migration cost from our existing prototype was 3 days
versus 3 weeks for Firebase, (3) Firebase pricing breaks at the row counts
ParryAI's threat-event ingestion hits within month 6.

Dissenting risk: scalability-architect flagged Postgres write bottlenecks
above ~10k events/sec. Logged in [open-risks-2026-02].
```

**2. Bulk migrate** an existing memory directory (for example, your
existing Claude Code MEMORY files):

```bash
mkdir -p ~/.saido/memory/saido
cp -r ~/.claude/projects/your-project/memory/*.md ~/.saido/memory/saido/
```

**3. Have the MCP host write them.** Once the wire-up is live, ask the host
to call `memory.write` to save things. Frontmatter is generated
automatically.

---

## Session capture (recommended, post-MVP)

This pattern is documented but not yet auto-installed; wire it manually.

The single highest-leverage habit for compounding memory: at the end of
each session, summarize and ingest. Configure a host hook (Claude Code's
`Stop` hook in `~/.claude/settings.json`) that runs:

```bash
# pseudo-code; actual hook script TBD in a future Saido Agent release
saido-agent session-capture --transcript "$LAST_TRANSCRIPT" \
                            --project saido \
                            --memory-root "$SAIDO_MEMORY_ROOT"
```

The capture summarizes the transcript into:

- decisions made
- facts learned about projects
- things the host got wrong (these train the corpus to correct future
  hallucinations on the same topic)
- open questions / TODOs

Each becomes a memory note in the appropriate project directory. After a
few months of usage, the corpus contains hundreds of decision notes,
session summaries, and architecture snapshots — all retrievable in <10ms.

---

## Backend selection (V1 vs V2)

The MCP server picks a backend at startup based on `$SAIDO_MEMORY_BACKEND`:

| Value | Backend | When |
|---|---|---|
| `embedded` (default) | `EmbeddedMemoryBackend` — SmartRAG in-process | Most users, today |
| `remote` | `RemoteMemoryBackend` — proxies to long-lived SaidoAgent FastAPI | When the V2 sidecar ships |

Switch backends by exporting the env var BEFORE the host spawns the MCP
server (i.e., set it in `~/.claude.json`'s `env` block). Switching at
runtime is intentionally not supported — restart the host.

---

## Troubleshooting

**"Server `saido-memory` failed to start" / no tools listed.**
Run the binary manually to see the error:

```bash
saido-memory-mcp
# Should print MCP protocol output and wait for stdin
```

If you get `ERROR: The 'mcp' package is required`, run
`pip install -e '.[mcp]'` from the V2 repo root. If you get `command not
found`, the entrypoint isn't on `PATH` — find the venv binary path and
hard-code it as `command` in `~/.claude.json`.

**Search returns empty for everything.**
Check the corpus directory exists and has `.md` files:

```bash
ls $SAIDO_MEMORY_ROOT/saido/
```

If empty, you haven't seeded the corpus yet. See **Seeding** above.

**Search works for one project but not another.**
This is the tenant boundary working. Each project is a hard partition. If
you want a fact to be visible in multiple projects, write it under
`shared/` and have the host search both `<project>` and `shared`.

**SmartRAG isn't installed and search is slow.**
The embedded backend falls back to a lexical filesystem scan when SmartRAG
is unavailable. This works but is O(n) per project. Install SmartRAG
(included as a Saido Agent dependency) to get sub-10ms retrieval.

**Hallucination persists despite the MCP wire-up.**
The MCP server is a retrieval surface, not a behavior. The host still
needs the **three mechanisms** above (grounding / citation / empty-result
reflex) baked into its system prompt or skills. Without those, the host
has the *option* to query memory but not the *requirement*.

---

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
