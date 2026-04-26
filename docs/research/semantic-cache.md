# Semantic Cache — Research and Decisions

This is the research that shaped the [semantic Q→A cache](../architecture/semantic-cache.md). The implementation is documented in the architecture section; this page is the *reasoning* — what we evaluated, what we rejected, and why the chosen design is paranoid by default.

## Recommendation in two sentences

Use Qdrant (we already run it) as the backing store, gate every hit through a **strict cosine-distance threshold + LLM-as-judge**, and never cache email-channel or time-sensitive responses. Vector similarity alone cannot be trusted for cache hits in production; the judge is non-optional.

## The core problem with naïve semantic caches

Two questions can embed nearly identically and demand opposite answers:

| Question A | Question B | Cosine distance | Correct to share answer? |
|---|---|---|---|
| "Is the GRE required for CS PhD?" | "Is the GRE waived for CS PhD?" | ~0.05 | **No** — answers invert |
| "GRE requirement for CS PhD?" | "GRE requirement for MBA?" | ~0.04 | **No** — different program |
| "What is the application deadline?" | "When is the application deadline?" | ~0.02 | Yes |
| "Tell me about the CS PhD" | "What is the CS PhD program?" | ~0.06 | Yes |

A pure-similarity cache cannot distinguish rows 1–2 from rows 3–4. The [InfoQ banking case study](https://www.infoq.com/articles/reducing-false-positives-retrieval-augmented-generation/) measured ~99% false-positive rates at typical similarity thresholds. The MeanCache paper's benchmarks against GPTCache showed similar failure rates.

**Therefore:** any production semantic cache needs more than embedding similarity. We added two filters and an LLM judge.

## Architecture (chosen)

```
user_query
  → classify TTL + extract program slot          (heuristic, no LLM)
  → if volatile / email / too short → bypass cache
  → Qdrant lookup with hard filters: channel + program + expires_at>now
  → if no point → bypass
  → if cosine distance > 0.10 → bypass
  → LLM judge: "does cached answer fully and correctly answer new question?"
  → if NO → bypass
  → if YES → serve cached answer

post-CRAG (after validate):
  → if cached: skip
  → if not is_faithful: skip
  → if confidence < 0.80: skip
  → if not cacheable: skip
  → store(question, answer, sources, channel, program, ttl_class,
          retrieval_signature, expires_at)
```

The `retrieval_signature` (sorted set of `chunk.id` values that produced the answer) is the underrated trick: when ingest re-embeds documents, evict every cache entry whose evidence set overlaps with the changed chunks.

## Library evaluation

| Library | Verdict | Reason |
|---|---|---|
| **Qdrant** (chosen) | ✅ | Already running. Second collection is free. Native cosine, native payload filters, native delete-by-filter for eviction. |
| `redisvl SemanticCache` | Rejected | Would have meant adding Redis as a new service. Features (filterable_fields, sliding TTL, runtime threshold) are trivial to replicate on Qdrant. |
| `langchain-redis RedisSemanticCache` | Rejected | Wraps redisvl, default threshold 0.2 is **way** too loose for production. Same Redis-overhead objection. |
| `GPTCache` (zilliztech) | Rejected | Unmaintained. MeanCache benchmark: 233/700 false hits vs MeanCache's 89. The right answer in 2023, not 2026. |
| `Canopy` (Pinecone) | Rejected | Pinecone explicitly archived it. They direct users to Pinecone Assistant instead. |
| `MeanCache` | Inspiration only | Research, not a library. Borrowed the context-chain encoding idea (we don't fully use it yet). |

## Threshold tuning — why 0.10 cosine distance

The InfoQ banking study evaluated multiple embedding models against false-positive rates and found:

- `bge-m3` optimal at ~0.8 cosine *similarity* (≈ 0.2 distance)
- `e5-large` needed ~0.9 similarity (≈ 0.1 distance)
- Default LangChain `RedisSemanticCache` threshold (0.2 distance) → 99% FP rate in their dataset

We use Nomic Embed v1.5 (768-dim). Without an in-domain held-out set, we picked **0.10 distance** as a deliberately strict default. The LLM judge catches what slips through. The threshold is exposed as `CACHE_DISTANCE_THRESHOLD` for tuning once we have hit-rate data from real traffic.

**Rule of thumb:** when in doubt, tighten the threshold and lean on the judge. A miss is recoverable (full CRAG cycle); a wrong answer served from cache is not.

## TTL by class — why per-class, not global

Single-TTL caches fail in opposite directions simultaneously: stale answers for time-sensitive content *and* low hit rate for stable content. Three classes:

| Class | Examples | TTL | Source |
|---|---|---|---|
| stable | program overview, faculty list, "what is X program" | 7 days | catalog rarely changes |
| semi | GRE/TOEFL policy, tuition, requirements | 24 hours | per-term content |
| volatile | deadlines, "still open", fee waiver windows, "my application" | **never cache** | wrong tomorrow |

Implementation: `cache_policy.classify_ttl()` is a single regex pass over the question. Cheap, deterministic, easy to tune by editing keyword lists.

## Hard vs soft filters — programs are hard

A *soft* signal would be: include program slug as metadata, hope embeddings + threshold separate "GRE for CS PhD" from "GRE for MBA". They don't — the embeddings cluster too tightly.

**Hard filter at lookup time** (`FieldCondition` with `MatchValue` on `program`) is the only design that survives. If the new question doesn't extract a program slug, we look only at entries with no program either; we never serve a program-specific answer to a generic question.

The program extractor (`cache_policy.extract_program`) is a small regex table. It's the cheapest thing to extend when a new program ships:

```python
("cs_phd",   re.compile(r"\b(cs|computer science)\b.*\b(phd|ph\.?d|doctorate)\b", re.I)),
("cs_ms",    re.compile(r"\b(cs|computer science)\b.*\b(ms|m\.?s|master'?s?)\b", re.I)),
("mba",      re.compile(r"\bmba\b", re.I)),
# ...
```

A future iteration could let the classifier LLM emit the slug — at the cost of an LLM call on every query. Not worth it unless regex coverage drops.

## What we explicitly chose **not** to do

### Not caching email channel

Email replies include a greeting, a sender-specific opening sentence, and (often) reference the prior message. Caching the verbatim answer body is doable in principle but the per-message variation makes hit rate near-zero, and the risk of leaking one student's framing into another student's reply is unacceptable.

`cache_policy.is_cacheable()` returns `False` for `channel != "web"`. Email always re-generates.

### Not adding Redis

Adding Redis would mean: a new systemd unit, a new failure mode, new env vars, new backup story, a second eviction model to reason about. Qdrant is already there. The `SemanticCache` protocol means we can swap to Redis later in one file.

### Not skipping the LLM judge

A 150 ms judge call is the difference between "useful cache" and "lawsuit-adjacent answers". The math: a cache hit without judge runs the original retrieve+generate cycle (~3–5 s) once and serves cached forever. With judge it's 150 ms × hit-count. Even at 1000 hits/day the judge cost is trivial; the cost of one wrong answer to a prospective student is not.

### Not measuring hit rate before shipping

This is contra TrueFoundry / Preto playbook advice ("instrument before caching"). We chose to ship behind a kill-switch (`CACHE_ENABLED=false`) and measure live. Justification: admissions traffic is bursty around deadline season, and a week of shadow logging would have delayed the work without changing the design choices materially.

If hit rates turn out to be < 5% in steady state, we'll reconsider the LLM-judge cost and possibly drop it for a second-tier cache (FAQ-only, no live writes).

### Not using a single global TTL

Already covered — see TTL section. The Redis playbook is explicit: per-class or you get stale answers and low hit rate simultaneously.

## Confidence floor for writes — why 0.80

The agent's confidence score is built up during the run:

- `0.40` baseline if there's any context
- `+0.20` if `evaluate` returned SUFFICIENT
- `+0.05–0.15` from reranker top score
- `+0.10 / -0.20` from `validate`'s faithfulness verdict

`0.80` corresponds to "sufficient context + good rerank + faithful answer". Below that, the agent itself isn't sure — caching its output would amplify that uncertainty across future hits.

This is the single most important property of the cache: **it only ever learns from answers the agent already trusts.** A bad answer can't pollute the cache because validation kills it before it gets there.

## Sources

- [InfoQ — Reducing False Positives in RAG Semantic Caching](https://www.infoq.com/articles/reducing-false-positives-retrieval-augmented-generation/) (banking case study, threshold tuning data)
- [redisvl SemanticCache user guide](https://docs.redisvl.com/en/latest/user_guide/03_llmcache.html)
- [LangChain `RedisSemanticCache` reference](https://reference.langchain.com/python/langchain-redis/cache/RedisSemanticCache)
- [Redis — What is semantic caching?](https://redis.io/blog/what-is-semantic-caching/)
- [MeanCache: User-Centric Semantic Cache (arXiv 2403.02694)](https://arxiv.org/abs/2403.02694)
- [GPTCache repo](https://github.com/zilliztech/GPTCache)
- [Canopy archived](https://github.com/pinecone-io/canopy)
- [Semantic Caching for Low-Cost LLM Serving (arXiv 2508.07675)](https://arxiv.org/abs/2508.07675)
- [Apple ML Research — Asynchronous Verified Semantic Caching](https://machinelearning.apple.com/research/semantic-caching)
- [TrueFoundry — Semantic Caching production guide](https://www.truefoundry.com/blog/semantic-caching)
- [Preto.ai — Semantic Caching for LLM APIs: Real-World Hit Rates](https://preto.ai/blog/semantic-caching-llm/)
