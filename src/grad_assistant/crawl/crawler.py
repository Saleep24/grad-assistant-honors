"""Web crawler using Crawl4AI for university website ingestion."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urljoin, urlparse

import structlog
from attrs import Factory, define, field
from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig

from grad_assistant.config import Settings
from grad_assistant.core.models import Document

logger = structlog.get_logger()


@define
class WebCrawler:
    """Crawls a university website and produces Document objects.

    Respects depth limits and domain filtering. Outputs clean markdown.
    """

    _settings: Settings
    _domain: str = field(init=False)

    def __attrs_post_init__(self) -> None:
        self._domain = urlparse(self._settings.crawl_base_url).netloc

    async def load(self) -> list[Document]:
        """Crawl the configured base URL and return Documents."""
        s = self._settings
        s.crawl_output_dir.mkdir(parents=True, exist_ok=True)

        visited: set[str] = set()
        documents: list[Document] = []
        queue: list[tuple[str, int]] = [(s.crawl_base_url, 0)]

        browser_config = BrowserConfig(headless=True)
        crawler_config = CrawlerRunConfig(
            word_count_threshold=50,
            excluded_tags=["nav", "footer", "header", "script", "style"],
            exclude_external_links=True,
        )

        async with AsyncWebCrawler(config=browser_config) as crawler:
            while queue and len(documents) < s.crawl_max_pages:
                url, depth = queue.pop(0)
                normalized = self._normalize_url(url)

                if normalized in visited:
                    continue
                visited.add(normalized)

                logger.info("crawling", url=normalized, depth=depth, total=len(documents))

                try:
                    result = await crawler.arun(url=normalized, config=crawler_config)
                except Exception:
                    logger.exception("crawl_failed", url=normalized)
                    continue

                if not result.success or not result.markdown_v2:
                    logger.warning("crawl_empty", url=normalized)
                    continue

                markdown = result.markdown_v2.raw_markdown or ""
                if len(markdown.strip()) < 100:
                    continue

                doc = Document(
                    url=normalized,
                    title=result.metadata.get("title", "") if result.metadata else "",
                    content=markdown,
                    metadata={
                        "depth": depth,
                        "description": (result.metadata or {}).get("description", ""),
                    },
                )
                documents.append(doc)
                self._save_document(doc)

                if depth < s.crawl_max_depth:
                    for link in result.links.get("internal", []):
                        href = link.get("href", "")
                        child_url = urljoin(normalized, href)
                        if self._is_valid_url(child_url) and child_url not in visited:
                            queue.append((child_url, depth + 1))

        logger.info("crawl_complete", total_documents=len(documents))
        return documents

    def _normalize_url(self, url: str) -> str:
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"

    def _is_valid_url(self, url: str) -> bool:
        parsed = urlparse(url)
        if parsed.netloc != self._domain:
            return False
        skip_extensions = {".pdf", ".jpg", ".png", ".gif", ".css", ".js", ".zip", ".doc", ".docx"}
        path_lower = parsed.path.lower()
        return not any(path_lower.endswith(ext) for ext in skip_extensions)

    def _save_document(self, doc: Document) -> None:
        safe_name = doc.id[:12]
        filepath = self._settings.crawl_output_dir / f"{safe_name}.json"
        filepath.write_text(json.dumps(doc.model_dump(), default=str, indent=2))
