"""Clean and normalize crawled markdown content."""

from __future__ import annotations

import re

from attrs import Factory, define


@define
class MarkdownCleaner:
    """Strips noise from crawled markdown while preserving semantic structure."""

    _noise_patterns: list[re.Pattern] = Factory(lambda: [
        re.compile(r"!\[.*?\]\(.*?\)"),           # images
        re.compile(r"\[Skip to .*?\]\(.*?\)"),     # skip-nav links
        re.compile(r"<!--.*?-->", re.DOTALL),      # HTML comments
        re.compile(r"<script.*?</script>", re.DOTALL | re.IGNORECASE),
        re.compile(r"<style.*?</style>", re.DOTALL | re.IGNORECASE),
        re.compile(r"\n{4,}"),                     # excessive blank lines
    ])

    def clean(self, content: str) -> str:
        text = content
        for pattern in self._noise_patterns:
            text = pattern.sub("\n", text)

        lines = []
        for line in text.split("\n"):
            stripped = line.rstrip()
            if stripped and not re.match(r"^[\s\-=_*]{1,}$", stripped):
                lines.append(stripped)
            elif lines and lines[-1] != "":
                lines.append("")

        text = "\n".join(lines).strip()

        if len(text) < 100:
            return ""

        return text

    def extract_sections(self, content: str) -> list[dict[str, str]]:
        """Split markdown into sections by headers."""
        sections: list[dict[str, str]] = []
        current_header = ""
        current_lines: list[str] = []

        for line in content.split("\n"):
            if re.match(r"^#{1,4}\s+", line):
                if current_lines:
                    sections.append({
                        "header": current_header,
                        "content": "\n".join(current_lines).strip(),
                    })
                current_header = re.sub(r"^#+\s*", "", line).strip()
                current_lines = []
            else:
                current_lines.append(line)

        if current_lines:
            sections.append({
                "header": current_header,
                "content": "\n".join(current_lines).strip(),
            })

        return [s for s in sections if s["content"]]
