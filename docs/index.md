# Graduate Admissions Assistant

An AI assistant that answers prospective graduate students' questions about University of Southern Mississippi admissions, programs, deadlines, and requirements — grounded in the official Graduate Bulletin. Designed to relieve graduate coordinators from repetitive email triage.

The system reaches students through three channels — Web UI, CLI, Email auto-reply — all backed by the same LangGraph CRAG agent.

## What's here

| Section | Read this when |
|---|---|
| [Getting Started](getting-started.md) | You're setting up a fresh checkout |
| [Architecture → Overview](architecture/overview.md) | You want the system diagram and the 8-node CRAG flow |
| [Architecture → Retrieval](architecture/retrieval.md) | You're working on RAG vs CAG, hybrid search, or rerank |
| [Architecture → Semantic Cache](architecture/semantic-cache.md) | You're touching the cache layer |
| [Developer → Standards](developer/standards.md) | You're writing or reviewing code |
| [Developer → Codebase Tour](developer/codebase.md) | You need to find a file fast |
| [Research → Plan vs Reality](research/deviations.md) | You spotted something that contradicts the original plan |
| [Research → Semantic Cache](research/semantic-cache.md) | You're tuning thresholds or considering a different cache backend |
| [Operations → Deployment](operations/deployment.md) | You're standing up a new machine |
| [Operations → CD](operations/continuous-deployment.md) | You're wiring the GitHub runner |
| [Operations → Runbook](operations/runbook.md) | Something's broken, or you need the env-var reference |

## Status

- ✅ Web UI, CLI, and Email auto-reply channels live
- ✅ 8-node CRAG agent with semantic Q→A cache + LLM judge
- ✅ Two retrieval modes (Hybrid RAG, full-document CAG) behind one protocol
- ✅ Continuous deployment from `git push main` (~15-30s push-to-live)
- ⏳ Hit-rate dashboard for the cache (logs are emitted; no aggregation yet)
- ⏳ RAGAS evaluation gate in CI (script exists; not wired)

## Why this is documented separately from the code

The `/api/swagger` endpoint shows you the HTTP surface. It can't tell you why we picked Qdrant over Redis, why the cache has an LLM judge, or which parts of the original plan we walked away from. Those decisions are durable — they outlive any specific function — and they live here.

If something in the code surprises you, check [Plan vs Reality](research/deviations.md) before assuming it's a bug. Most surprises are deliberate.
