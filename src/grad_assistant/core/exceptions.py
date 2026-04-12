class GradAssistantError(Exception):
    """Base exception for the application."""


class CrawlError(GradAssistantError):
    """Raised when crawling fails."""


class IngestionError(GradAssistantError):
    """Raised when document ingestion fails."""


class RetrievalError(GradAssistantError):
    """Raised when retrieval fails."""


class LLMError(GradAssistantError):
    """Raised when LLM generation fails."""
