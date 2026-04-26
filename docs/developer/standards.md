# Developer Standards

These are the conventions used throughout the codebase. Following them keeps the system swappable, testable, and small.

## SOLID, applied

### Single Responsibility — modules and nodes

Every file has one job. The `agent/nodes.py` file builds one node per public function; each node is a closure over its dependencies and returns partial state. Routing lives in `agent/graph.py`. Prompts live in `agent/prompts.py`. The cache backend, the judge, and the policy heuristics are three separate files because they fail independently.

If a file grows a second responsibility, split it.

### Open / Closed — protocols, not inheritance

We do not subclass. Every pluggable component is a `Protocol` in `core/protocols.py`. Concrete classes satisfy it structurally. New providers, retrievers, caches, and rerankers go into their own file and register in `api/dependencies.py`.

```python
# core/protocols.py
@runtime_checkable
class SemanticCache(Protocol):
    async def lookup(self, query: str, *, channel: str, program: str | None) -> CacheHit | None: ...
    async def store(self, entry: CacheEntry) -> None: ...
    ...
```

```python
# api/dependencies.py — single place where the object graph is wired
@lru_cache
def get_semantic_cache() -> SemanticCache:
    settings = get_settings()
    if not settings.cache_enabled:
        return _NoOpSemanticCache()
    return QdrantSemanticCache(settings=settings, embedder=get_embedder())
```

The agent never imports `QdrantSemanticCache`. It imports the protocol.

### Liskov / Interface Segregation

Protocols are narrow. `SemanticCache` has four methods. `LLMProvider` has two. `Retriever` has one. We never bundle unrelated methods into a fat interface — that's how new implementations get blocked by methods they don't need.

### Dependency Inversion — DI via `lru_cache` factories

Every component is constructed in `api/dependencies.py` via `@lru_cache` factory functions. Two consequences:

- **Single instance** of each component process-wide (the cache is the singleton)
- **Clear graph**: read `dependencies.py` top-to-bottom and you've read the entire object construction order

No service locator. No DI framework. Just functions.

## DRY, with judgement

- **Reuse the embedder.** Both ingest and the cache embed text. There is one `FastEmbedEmbedder`, behind the `Embedder` protocol, instantiated once.
- **Reuse the Qdrant client config.** `QdrantStore` (corpus) and `QdrantSemanticCache` (cache) both read host/port/api_key from `Settings` — the connection logic isn't copy-pasted, it's the same `Settings` access.
- **One source of truth for prompts.** `agent/prompts.py`. Every prompt that goes to an LLM lives there as a module-level constant.

DRY does **not** mean "factor out three lines that look similar." Three similar lines are better than a premature abstraction. We factor when the duplication is causing real divergence.

## attrs over dataclasses

Concrete classes use `@define` from `attrs`:

```python
@define
class QdrantSemanticCache:
    _settings: Settings
    _embedder: Embedder
    _client: AsyncQdrantClient = field(init=False)

    def __attrs_post_init__(self) -> None:
        self._client = AsyncQdrantClient(...)
```

Why attrs:

- `_field` names are accepted as `field` constructor kwargs (attrs strips the underscore) — keeps the public API clean while marking internal state
- `__attrs_post_init__` for late-init resources (clients, models)
- Less boilerplate than dataclasses, more flexible

Pydantic `BaseModel` is reserved for I/O models in `core/models.py` (request/response shapes, validation) — not for service classes.

## Comments — write almost none

We do not write comments that restate the code. Function and variable names already do that work. Comments are reserved for:

- A non-obvious *why* (a hidden constraint, a workaround for a specific bug)
- A subtle invariant a future reader would otherwise miss
- Behaviour that would surprise someone who hasn't read the surrounding context

A comment that says "we deliberately use cosine *distance* not similarity, because Qdrant returns similarity in `score`" earns its keep. A comment that says "loop over results" does not.

No multi-paragraph docstrings. No "removed X" tombstones. No references to which PR added which line — that belongs in git history.

## Logging via structlog

```python
logger = structlog.get_logger()

logger.info("cache_hit",
            distance=round(hit.distance, 4),
            ttl_class=ttl_class,
            program=program)
```

- Event name is a snake_case verb (`cache_hit`, `agent_invocation_failed`, `classified`).
- Structured fields, never f-strings. We grep on event names and field values.
- `logger.exception("...")` inside `except`, never `logger.error(str(e))`.

## Configuration

All settings in `Settings` (pydantic-settings) in `config.py`. All loaded from `.env`. Adding a new setting:

1. Add the typed field to `Settings` with a sensible default.
2. Add the env var to `.env.example` with a comment explaining the choice.
3. Read it via `get_settings()` — never via `os.environ`.

Settings flow into components via DI factories, never via globals.

## Async or sync — a rule

The retrieval and storage stack is **async** (FastAPI, Qdrant async client, httpx). The embedder, reranker, and policy heuristics are **sync** (CPU-bound, no benefit from `async`). Don't fake-async a sync function.

## Testing posture

We currently have no `tests/` directory. The protocol layer is the seam where tests will land. When tests are added:

- Test the agent graph by stubbing the four protocols (`LLMProvider`, `Retriever`, `SemanticCache`, `CacheJudge`).
- Test cache_policy heuristics directly — they're pure functions over strings.
- Don't test against real Qdrant in unit tests; use a fake that satisfies `SemanticCache`.

A working stub graph build (used in the smoke test for the cache work) lives in [Codebase Tour](codebase.md#smoke-tests-without-tests).

## Channel-awareness

The agent has one prompt set per channel (web, email). Channel is part of `AgentState`. It's also part of the cache key (only `web` is cached). When adding a new channel:

- Add a system prompt in `prompts.py`.
- Extend `_SYSTEM_PROMPTS` in `nodes.py`.
- Decide cacheability — if responses are personalised, don't cache (set in `cache_policy.is_cacheable`).

## What not to do

- **Don't add framework abstractions for hypothetical future cases.** If we ever need to swap Qdrant for Redis, we'll write `RedisSemanticCache` then. Until then, one concrete class is enough.
- **Don't add error handling for impossible cases.** Trust internal code and framework guarantees. Validate at boundaries (HTTP, IMAP, env vars), not between two of our own functions.
- **Don't introduce backwards-compatibility shims.** This is a single-deployment project. When a name changes, change it everywhere.
- **Don't put data in the repo.** `data/` is gitignored. The bulletin PDF lives on the home server's disk, not in git.
