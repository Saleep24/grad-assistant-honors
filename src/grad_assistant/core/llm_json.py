"""Parse a JSON object out of an LLM response, tolerating code fences and prose."""

from __future__ import annotations

import json
import re


def parse_llm_json(text: str) -> dict | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
        cleaned = re.sub(r"```\s*$", "", cleaned).strip()
    try:
        obj = json.loads(cleaned)
    except ValueError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            return None
        try:
            obj = json.loads(match.group(0))
        except ValueError:
            return None
    return obj if isinstance(obj, dict) else None
