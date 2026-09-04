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
from grad_assistant.core.llm_json import parse_llm_json
from grad_assistant.core.protocols import LLMProvider

logger = structlog.get_logger()

JUDGE_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "cache_match_verdict",
        "schema": {
            "type": "object",
            "properties": {
                "is_match": {"type": "boolean"},
                "reason": {"type": "string"},
            },
            "required": ["is_match", "reason"],
        },
    },
}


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
        response = await self._llm.generate_structured(
            prompt, response_format=JUDGE_RESPONSE_FORMAT
        )
        verdict = parse_llm_json(response)
        if verdict is not None and isinstance(verdict.get("is_match"), bool):
            is_match = verdict["is_match"]
            reason = str(verdict.get("reason", ""))[:120]
        else:
            is_match = response.strip().upper().startswith("YES")
            reason = "free-text fallback"
        logger.info("cache_judge", is_match=is_match, reason=reason)
        return is_match
