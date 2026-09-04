"""Heuristics that gate cache reads and writes.

These are intentionally fast and deterministic — no LLM call. The semantic
*match* decision (does the cached answer satisfy this query?) lives in the
LLM judge; this module decides things that don't need a model:

  - Is this question time-sensitive? (deadlines, "still open") → never cache
  - Does it target a specific program? → use as a hard filter so program
    collisions don't share a cache slot
  - How long should an answer live? (stable/semi)

Extending the keyword tables here is the cheapest way to tune cache behaviour.
"""

from __future__ import annotations

import re
import time

# Time-sensitive or personalised — never cache, never serve from cache.
# Prices change every year: a cached tuition figure served next term is
# financially wrong, so cost questions are volatile, not semi-stable.
_NEVER_CACHE = re.compile(
    r"\b("
    r"deadline|deadlines|"
    r"still open|currently open|already closed|"
    r"this (?:semester|term|year|week|month)|"
    r"right now|today|tonight|"
    r"tuition|fees?|costs?|price|pricing|how much|per credit hour|"
    r"my (?:application|gpa|score|status|test|transcript)|"
    r"i (?:submitted|applied|sent|paid|registered)"
    r")\b",
    re.IGNORECASE,
)

# Per-term content (test policy/funding levels) — short TTL.
_SEMI_STABLE = re.compile(
    r"\b("
    r"gre|toefl|ielts|test scores?|"
    r"requirements?|prereq|prerequisite|"
    r"funding|stipend|assistantship|scholarship|fellowship"
    r")\b",
    re.IGNORECASE,
)

# Program slug detection — extend as new program pages are ingested. The
# regex must match the program *together with* a degree marker so a generic
# "computer science" question doesn't get pinned to a specific slug.
_PROGRAM_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("cs_phd", re.compile(r"\b(cs|computer science)\b.*\b(phd|ph\.?d|doctorate)\b", re.I)),
    ("cs_ms", re.compile(r"\b(cs|computer science)\b.*\b(ms|m\.?s|master'?s?)\b", re.I)),
    ("psych_phd", re.compile(r"\bpsychology\b.*\b(phd|ph\.?d|doctorate)\b", re.I)),
    ("psych_ms", re.compile(r"\bpsychology\b.*\b(ms|m\.?s|master'?s?)\b", re.I)),
    ("mba", re.compile(r"\bmba\b", re.I)),
    ("nursing_dnp", re.compile(r"\bnursing\b.*\b(dnp|doctor of nursing)\b", re.I)),
    ("nursing_phd", re.compile(r"\bnursing\b.*\b(phd|ph\.?d|doctorate)\b", re.I)),
    ("education_phd", re.compile(r"\beducation\b.*\b(phd|ph\.?d|ed\.?d|doctorate)\b", re.I)),
]


def classify_ttl(question: str) -> str:
    """Return one of: 'volatile' | 'semi' | 'stable'."""
    if _NEVER_CACHE.search(question):
        return "volatile"
    if _SEMI_STABLE.search(question):
        return "semi"
    return "stable"


def extract_program(question: str) -> str | None:
    """Return a program slug if the question targets a specific program."""
    for slug, pattern in _PROGRAM_PATTERNS:
        if pattern.search(question):
            return slug
    return None


def is_cacheable(question: str, channel: str, ttl_class: str, *, min_length: int) -> bool:
    """Whether a question/answer pair may be read from or written to cache.

    Email-channel responses are excluded because they include personalised
    greetings and per-message context that mustn't leak across recipients.
    """
    if channel != "web":
        return False
    if ttl_class == "volatile":
        return False
    if len(question.strip()) < min_length:
        return False
    return True


def ttl_seconds(ttl_class: str, *, stable: int, semi: int) -> int:
    """Map a TTL class to a duration in seconds. 0 means do not cache."""
    return {"stable": stable, "semi": semi}.get(ttl_class, 0)


def now_seconds() -> int:
    return int(time.time())
