from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # LLM
    llm_model: str = "ollama/llama3.1:8b"
    llm_base_url: str | None = "http://localhost:11434"
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    llama_api_key: str | None = None
    gemini_api_key: str | None = None

    # Retrieval mode: "rag" (Qdrant vector search) or "cag" (load full document)
    retrieval_mode: str = "rag"
    cag_source_path: Path = Path("data/bulletin.pdf")

    # If set, any file:// source URL in retrieved chunks is replaced with this URL.
    # Useful when the ingested content is a local PDF but you want to cite the
    # online catalog page to the end user. Leave empty to keep file:// URLs.
    canonical_source_url: str = ""

    # Embeddings
    embedding_model: str = "nomic-ai/nomic-embed-text-v1.5"

    # Qdrant
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_api_key: str | None = None  # required for Qdrant Cloud, ignored locally
    qdrant_collection: str = "grad_assistant"

    # Reranker
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    # Semantic Q→A cache (post-validate, gated by LLM judge).
    # Stored in a separate Qdrant collection from the RAG corpus.
    cache_enabled: bool = True
    cache_collection: str = "grad_cache"
    # Cosine *distance* — anything looser than this is treated as a miss.
    # Defaults are deliberately strict; the LLM judge catches what slips through.
    cache_distance_threshold: float = 0.10
    cache_min_confidence_to_write: float = 0.80
    cache_min_query_length: int = 15
    # TTL by class (seconds). The "volatile" class is never cached.
    cache_ttl_stable: int = 7 * 24 * 3600  # 7 days
    cache_ttl_semi: int = 24 * 3600        # 24 hours

    # Crawl
    crawl_base_url: str = "https://www.usm.edu"
    crawl_max_depth: int = 3
    crawl_max_pages: int = 200
    crawl_output_dir: Path = Path("data/raw")

    # Ingest
    chunk_size: int = 500
    chunk_overlap: int = 50
    processed_dir: Path = Path("data/processed")

    # API
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    # Admin endpoints return 503 until this is set.
    admin_token: str | None = None
    chat_rate_limit_per_minute: int = 20
    chat_max_message_length: int = 2000

    # Logging
    log_level: str = "INFO"

    # Question analytics (local JSONL, no user identity)
    analytics_enabled: bool = True
    analytics_path: Path = Path("data/analytics/questions.jsonl")

    # Answer feedback (local JSONL, no user identity)
    feedback_path: Path = Path("data/feedback/feedback.jsonl")


def get_settings() -> Settings:
    return Settings()
