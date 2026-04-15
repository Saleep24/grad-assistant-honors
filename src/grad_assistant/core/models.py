from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import uuid4

from pydantic import BaseModel, Field


class Document(BaseModel):
    """A raw document from a crawled page or PDF."""

    id: str = Field(default_factory=lambda: uuid4().hex)
    url: str
    title: str = ""
    content: str
    content_type: str = "text/markdown"
    metadata: dict = Field(default_factory=dict)
    crawled_at: datetime = Field(default_factory=datetime.utcnow)


class Chunk(BaseModel):
    """A processed chunk ready for embedding and storage."""

    id: str = Field(default_factory=lambda: uuid4().hex)
    document_id: str
    content: str
    context: str = ""  # contextual preamble added by contextualizer
    metadata: dict = Field(default_factory=dict)
    start_index: int = 0
    end_index: int = 0

    @property
    def enriched_content(self) -> str:
        """Content with contextual preamble prepended."""
        if self.context:
            return f"{self.context}\n\n{self.content}"
        return self.content


class RetrievalResult(BaseModel):
    """A single result from the retrieval pipeline."""

    chunk: Chunk
    score: float
    source: str = "hybrid"  # which retrieval method produced this


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class ChatMessage(BaseModel):
    role: MessageRole
    content: str


class ChatRequest(BaseModel):
    message: str
    conversation_id: str | None = None


class ChatResponse(BaseModel):
    answer: str
    sources: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    conversation_id: str = Field(default_factory=lambda: uuid4().hex)


class UsageStats(BaseModel):
    """Cumulative token usage across one or more LLM calls."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    calls: int = 0

    def add(self, prompt: int, completion: int) -> None:
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.total_tokens += prompt + completion
        self.calls += 1

    def reset(self) -> None:
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0
        self.calls = 0
