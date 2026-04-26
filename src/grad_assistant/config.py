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

    # Logging
    log_level: str = "INFO"


def get_settings() -> Settings:
    return Settings()
