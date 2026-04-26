# Semantic Q→A Cache

A two-stage validator sits in front of the CRAG agent: a Qdrant cosine-distance gate followed by an LLM judge. The first stage is fast; the second is the safety net.

## Why it exists

Repeated questions ("What is the GRE requirement?", "How do I apply?", "Tell me about the CS PhD") used to re-run the full retrieve → evaluate → generate → validate cycle every time. That's 4–5 LLM calls per question. The Q→A cache short-circuits that to **1 LLM call** (the judge) on a hit.

But cosine similarity alone is unsafe: in production, naïve vector caches false-positive at terrifying rates (the [InfoQ banking case](../research/semantic-cache.md#sources) measured ~99% FP at default thresholds). Two questions can embed nearly identically and demand opposite answers — "Is the GRE *required*?" vs "Is the GRE *waived*?". So the cache is gated.

## Flow

```mermaid
flowchart TB
    Q[question] --> CL[classify TTL<br/>extract program slot]
    CL -->|volatile / email channel<br/>too short| BYPASS[skip cache → retrieve]
    CL --> LK[Qdrant lookup<br/>filter: channel + program + expires_at>now]
    LK -->|no point| BYPASS
    LK -->|point found| TH[distance < 0.10?]
    TH -->|no| BYPASS
    TH -->|yes| J[LLM judge<br/>YES/NO]
    J -->|NO| BYPASS
    J -->|YES| HIT[serve cached answer]
    BYPASS --> CRAG[full CRAG cycle]
    CRAG --> V[validate]
    V -->|faithful + confidence ≥ 0.80<br/>+ cacheable| W[cache_write]
    V -->|otherwise| END
    W --> END
```

## Three filters, applied in order

### 1. Cacheability gate (heuristic, deterministic)

Before any vector work, `cache_policy.is_cacheable()` short-circuits:

| Reason | Examples | Effect |
|---|---|---|
| Time-sensitive | "deadline", "still open", "this semester", "right now" | `ttl_class = volatile` → bypass |
| Personalised | "my application", "I submitted", "my GPA" | `ttl_class = volatile` → bypass |
| Non-web channel | email replies (greetings + sender context vary) | bypass |
| Too short | < 15 chars (typos, fragments) | bypass |

Source: `src/grad_assistant/retrieval/cache_policy.py`. Extending the keyword tables here is the cheapest way to tune cache behaviour.

### 2. Hard filters at lookup (Qdrant payload filters)

```python
Filter(must=[
    FieldCondition(key="channel",     match=MatchValue(value="web")),
    FieldCondition(key="program",     match=MatchValue(value="cs_phd")),  # or "__none__"
    FieldCondition(key="expires_at",  range=Range(gt=now)),
])
```

Channel and program are **hard equality filters**, not soft signals. "GRE requirement?" embeds nearly identically across CS PhD, MBA, and Psych PhD — but answers diverge. Without a program filter, this is the single biggest false-positive source.

`expires_at > now` enforces TTL at read time (Qdrant has no native TTL).

### 3. Distance threshold + LLM judge

After the filters, Qdrant returns the nearest neighbour. We require:

- **cosine distance < 0.10** (deliberately tight — research recommends 0.08–0.12)
- **LLM judge says YES** to:

> *Does the cached answer fully and correctly answer the new question? Reject if the program differs, the intent is inverted, or the cached answer would be misleading or incomplete. Respond YES or NO.*

The judge runs on every hit. It costs ~150ms and a few hundred tokens — still 5–10× cheaper than a full retrieve+generate cycle.

## TTL by class

Set at write time, enforced at read time via the `expires_at > now` filter:

| Class | Examples | TTL | Why |
|---|---|---|---|
| stable | Program overview, faculty list, "what is X program" | **7 days** | Catalog drift is rare |
| semi | GRE/TOEFL policy, tuition, requirements | **24 hours** | Per-term content; refresh nightly |
| volatile | Deadlines, "still open", fee waiver windows | **never cache** | Today's answer is wrong tomorrow |

All four are tunable via `.env` — `CACHE_TTL_STABLE`, `CACHE_TTL_SEMI`.

## Write gate

`cache_write` runs after `validate`. It writes only when **all** are true:

- The answer was generated this turn (not pulled from cache)
- `validate` returned `is_faithful = True`
- `confidence ≥ CACHE_MIN_CONFIDENCE_TO_WRITE` (default 0.80)
- The question is cacheable (web channel, non-volatile, ≥ 15 chars)
- TTL class is not `volatile`

This is the single most important property: **the cache only learns from answers the agent already trusts**.

## Corpus-drift eviction

Each cached entry stores its `retrieval_signature` — the sorted set of `chunk.id` values that produced the answer. When the ingest pipeline re-embeds documents, it can call:

```python
await cache.evict_by_chunk_ids(updated_chunk_ids)
```

…and Qdrant drops every cache entry whose evidence set overlaps. This is how we keep the cache from serving stale answers when the catalog updates mid-year.

## Configuration

All in `.env`. See [reference](../operations/runbook.md#configuration-reference) for full list.

```bash
CACHE_ENABLED=true
CACHE_COLLECTION=grad_cache
CACHE_DISTANCE_THRESHOLD=0.10        # cosine distance, 0..2
CACHE_MIN_CONFIDENCE_TO_WRITE=0.80
CACHE_MIN_QUERY_LENGTH=15
CACHE_TTL_STABLE=604800              # 7 days
CACHE_TTL_SEMI=86400                 # 24 hours
```

Set `CACHE_ENABLED=false` to disable without redeploying — the DI container hands back a no-op cache.

## What we did **not** do

- **Did not add Redis.** Qdrant is already running; a second collection is free. Adding Redis would mean a new systemd unit, new failure mode, new env vars.
- **Did not cache email-channel answers.** Email replies include greetings and sender context that mustn't leak across recipients. Email always re-generates.
- **Did not skip the LLM judge.** A 150ms judge call is the difference between "useful cache" and "lawsuit-adjacent answers". Vector similarity is not enough.
- **Did not use the LangChain `RedisSemanticCache` defaults.** Threshold 0.2 is where the false-positive horror stories come from.

For the full research and the trade-off analysis behind these choices, see [Semantic Cache Research](../research/semantic-cache.md).
