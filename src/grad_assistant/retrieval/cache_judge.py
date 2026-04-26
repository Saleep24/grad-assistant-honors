"""LLM-as-judge gate for semantic-cache hits.

Vector similarity alone produces too many false positives — questions with
inverted intent ("is GRE required" vs. "is GRE waived") or different program
contexts cluster tightly in embedding space. After a tight cosine-distance
match, the judge confirms the cached answer actually addresses the new query.

A judge call costs ~150ms and a few hundred tokens — still 5–10× cheaper than
a full retrieve+generate cycle, so it's free latency on a hit and cheap
insurance against a wrong answer.
"""

from __future__ import annotations

import structlog
from attrs import define

from grad_assistant.agent.prompts import CACHE_JUDGE_PROMPT
from grad_assistant.core.protocols import LLMProvider

logger = structlog.get_logger()


@define
class LLMCacheJudge:
    _llm: LLMProvider

    async def is_match(
        self, new_question: str, cached_question: str, cached_answer: str
    ) -> bool:
        prompt = CACHE_JUDGE_PROMPT.format(
            new_question=new_question,
            cached_question=cached_question,
            cached_answer=cached_answer,
        )
        response = await self._llm.generate(prompt)
        verdict = response.strip().upper()
        is_match = verdict.startswith("YES")
        logger.info("cache_judge", verdict=verdict[:10], is_match=is_match)
        return is_match
