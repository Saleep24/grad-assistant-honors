# Retrieval — RAG and CAG

The agent talks to retrieval through one protocol:

```python
class Retriever(Protocol):
    async def retrieve(self, query: str) -> list[RetrievalResult]: ...
```

Two implementations are interchangeable via `RETRIEVAL_MODE`:

- `RETRIEVAL_MODE=rag` → `HybridRetriever` (Qdrant dense + sparse + rerank)
- `RETRIEVAL_MODE=cag` → `CAGRetriever` (load one document, return it whole)

The agent code does not change between them.

## RAG mode — `HybridRetriever`

Three stages, all happen on every query:

```mermaid
flowchart LR
    Q[query] --> ED[embed dense<br/>Nomic v1.5]
    Q --> ES[embed sparse<br/>Qdrant BM42]
    ED --> QD[Qdrant query_points<br/>RRF fusion]
    ES --> QD
    QD --> R[Rerank top-20<br/>ms-marco-MiniLM]
    R --> T[top-5 chunks]
```

| Stage | What | Where |
|---|---|---|
| Embed dense | 768-dim Nomic Embed | `ingest/embedder.py` |
| Embed sparse | BM42 attention-weighted sparse | `ingest/embedder.py` |
| Hybrid fetch | Qdrant `Prefetch` × 2 + `FusionQuery(Fusion.RRF)` | `ingest/store.py` |
| Rerank | Cross-encoder, top-20 → top-5 | `retrieval/reranker.py` |
| Compose | Top-5 chunks become the agent's context | `retrieval/hybrid.py` |

Why hybrid and not dense-only: dense embeddings miss exact program names, course codes, and acronyms. BM42 catches them. RRF fusion combines the strengths without tuning weights.

Why reranking: dense + sparse fetches are recall-oriented. The cross-encoder is precision-oriented. Running it on a small candidate set (20) keeps latency under ~200ms on CPU and dramatically improves answer faithfulness.

## CAG mode — `CAGRetriever`

When the source corpus is small enough to fit in the LLM's context window (128K tokens or more on current models), CAG is dramatically simpler and avoids the embed/rerank overhead entirely.

```python
class CAGRetriever:
    async def retrieve(self, query: str) -> list[RetrievalResult]:
        # Returns the loaded document as a single RetrievalResult
        # The agent's `generate` step gets the entire bulletin as context
```

The model's context budget is the deciding factor (using a 128K-token budget):

| Source | Tokens | Fits in CAG? |
|---|---|---|
| Single program handbook (CS catalog) | ~12K | Yes — CAG is ideal |
| Full graduate bulletin | ~120K | Borderline — CAG works but eats most of the window |
| All university websites + bulletin | ~500K+ | No — RAG required |

For USM specifically: the CS-only catalog is CAG-friendly. The full bulletin is at the edge. Production uses RAG.

## Single Qdrant collection, two vectors

The corpus collection (`grad_assistant`) stores both dense and sparse vectors per chunk:

```python
vectors_config = {"dense": VectorParams(size=768, distance=COSINE)}
sparse_vectors_config = {"sparse": SparseVectorParams(...)}
```

Hybrid query uses Qdrant's `query_points` with two `Prefetch` blocks and a `FusionQuery(fusion=Fusion.RRF)` to fuse them — no client-side blending, no second store.

## Why we stayed away from a separate BM25 service

A separate Tantivy / Elasticsearch index would have been "by the book" hybrid search. Reasons we collapsed it into Qdrant:

- One container instead of two
- One ingest pipeline instead of "upsert to Qdrant + index in BM25"
- BM42 is good enough for our domain (handbook prose, not log search)
- Qdrant's RRF fusion is built in; we'd otherwise hand-roll fusion in Python

If at some scale BM42 stops being good enough, the swap point is one class behind the `Retriever` protocol. The rest of the system doesn't move.
