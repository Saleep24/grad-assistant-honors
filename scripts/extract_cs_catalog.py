#!/usr/bin/env python3
"""Extract Computer Science catalog content from catalog.usm.edu.

Paginates through the catalog search for "computer science", collects unique
program URLs (skipping individual courses to keep the output focused), fetches
each page, and writes a single markdown file suitable for CAG mode.

Output: data/cs_catalog.md — ready to use with CAG_SOURCE_PATH.
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import httpx
from bs4 import BeautifulSoup

BASE = "https://catalog.usm.edu"
# catoid=40 is the 2025-2026 Graduate Bulletin. Use catoid=39 for undergraduate.
CAT_OID = 40
SEARCH_QUERY = "computer science"
OUTPUT_PATH = Path("data/cs_catalog.md")
HEADERS = {"User-Agent": "Mozilla/5.0 (grad-assistant catalog extractor)"}

# Focus on program pages — courses are referenced by URL in the bot's answers,
# not reproduced in full. This keeps the CAG context small and overview-focused.
_PROGRAM_PATTERN = re.compile(r"preview_program\.php\?catoid=\d+&poid=\d+")

# Keywords that indicate a genuinely CS-related program (not a program merely
# mentioning "computer" in one elective)
_CS_TITLE_PATTERN = re.compile(
    r"\b(computer|computing|cyber|software|data science|information systems|informatics)\b",
    re.IGNORECASE,
)


async def _search_page(client: httpx.AsyncClient, page: int) -> set[str]:
    url = (
        f"{BASE}/search_advanced.php"
        f"?cur_cat_oid={CAT_OID}"
        f"&cpage={page}&ppage={page}&location=33"
        f"&filter%5Bkeyword%5D={SEARCH_QUERY.replace(' ', '+')}"
    )
    resp = await client.get(url, headers=HEADERS)
    if resp.status_code != 200:
        return set()

    soup = BeautifulSoup(resp.text, "html.parser")
    urls: set[str] = set()
    for link in soup.find_all("a", href=True):
        href = link["href"]
        if _PROGRAM_PATTERN.search(href):
            urls.add(urljoin(BASE, href.replace("www.usm.edu", "catalog.usm.edu")))
    return urls


async def _collect_program_urls(client: httpx.AsyncClient) -> set[str]:
    all_urls: set[str] = set()
    for page in range(1, 61):  # catalog search reports ~59 pages
        urls = await _search_page(client, page)
        new = urls - all_urls
        all_urls.update(urls)
        print(f"  search page {page}: +{len(new)} new programs (total {len(all_urls)})", flush=True)
        if not new and page > 5:
            break
        await asyncio.sleep(0.2)
    return all_urls


async def _fetch_page(client: httpx.AsyncClient, url: str) -> dict | None:
    try:
        resp = await client.get(url, headers=HEADERS)
    except httpx.HTTPError:
        return None
    if resp.status_code != 200:
        return None

    soup = BeautifulSoup(resp.text, "html.parser")
    title_el = soup.find("h1") or soup.find("title")
    title = title_el.get_text(strip=True) if title_el else ""

    content_el = (
        soup.find("td", class_="block_content")
        or soup.find("div", id="acalog-content")
        or soup.find("div", class_="program_preview_toc_area")
        or soup.body
    )
    if not content_el:
        return None

    for tag in content_el.find_all(["script", "style", "nav", "footer", "noscript"]):
        tag.decompose()

    text = content_el.get_text("\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) < 100:
        return None

    return {"title": title, "url": url, "content": text}


async def main() -> None:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        print(f"Searching catalog for: {SEARCH_QUERY!r}", flush=True)
        program_urls = await _collect_program_urls(client)
        print(f"\nFound {len(program_urls)} program URLs. Fetching each...\n", flush=True)

        sections: list[dict] = []
        for i, url in enumerate(sorted(program_urls), 1):
            print(f"[{i}/{len(program_urls)}] {url}", flush=True)
            page = await _fetch_page(client, url)
            if not page:
                continue
            # Filter: keep only programs whose title is actually CS-related
            if _CS_TITLE_PATTERN.search(page["title"]):
                sections.append(page)
                print(f"    kept: {page['title']}", flush=True)
            else:
                print(f"    skipped (not CS): {page['title']}", flush=True)
            await asyncio.sleep(0.2)

    # Write combined markdown
    with OUTPUT_PATH.open("w") as f:
        f.write("# USM Computer Science Catalog\n\n")
        f.write(f"Source: {BASE}\n")
        f.write(f"Compiled from {len(sections)} CS-related program pages.\n")
        f.write("For course details, follow the program page URLs below.\n\n")
        for s in sections:
            f.write("\n\n---\n\n")
            f.write(f"# {s['title']}\n\n")
            f.write(f"Source: {s['url']}\n\n")
            f.write(s["content"])
            f.write("\n")

    size = OUTPUT_PATH.stat().st_size
    print(f"\nWrote {OUTPUT_PATH} ({size:,} bytes, ~{size // 4:,} tokens)", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
