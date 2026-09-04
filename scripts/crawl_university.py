#!/usr/bin/env python3
"""Crawl the university website and save raw documents."""

import asyncio
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grad_assistant.config import get_settings
from grad_assistant.crawl.crawler import WebCrawler


async def main():
    settings = get_settings()
    print(
        f"Crawling {settings.crawl_base_url} "
        f"(max depth={settings.crawl_max_depth}, max pages={settings.crawl_max_pages})"
    )

    crawler = WebCrawler(settings)
    documents = await crawler.load()

    print(f"\nDone. Crawled {len(documents)} pages.")
    print(f"Raw documents saved to: {settings.crawl_output_dir.resolve()}")


if __name__ == "__main__":
    asyncio.run(main())
