"""LiteLLM-backed LLM provider — supports any model backend via config."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

import litellm
import structlog
from attrs import define, field

from grad_assistant.config import Settings
from grad_assistant.core.exceptions import LLMError
from grad_assistant.core.models import UsageStats

logger = structlog.get_logger()

litellm.suppress_debug_info = True

# Thinking models (Gemini 3.x) count their reasoning against this limit, so
# 1024 left some answers cut off mid-sentence. 4096 leaves room for both.
MAX_OUTPUT_TOKENS = 4096


@define
class LiteLLMProvider:
    """Provider-agnostic LLM access via LiteLLM.

    Swap models by changing LLM_MODEL in .env:
      - ollama/llama3.1:8b       → local Ollama
      - anthropic/claude-sonnet-4-20250514 → Anthropic API
      - openai/gpt-4o            → OpenAI API
    """

    _settings: Settings
    usage: UsageStats = field(factory=UsageStats)
    _model: str = field(init=False)
    _base_url: str | None = field(init=False)

    def __attrs_post_init__(self) -> None:
        self._model = self._settings.llm_model
        self._base_url = self._settings.llm_base_url or None
        if self._settings.anthropic_api_key:
            litellm.api_key = self._settings.anthropic_api_key
        if self._settings.openai_api_key:
            litellm.openai_key = self._settings.openai_api_key
        # LiteLLM reads Gemini keys from the process env, not litellm attrs
        if self._settings.gemini_api_key:
            os.environ["GEMINI_API_KEY"] = self._settings.gemini_api_key

    async def generate(self, prompt: str, system: str = "") -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            response = await self._acompletion_with_retry(
                model=self._model,
                messages=messages,
                api_base=self._base_url,
                temperature=0.1,
                max_tokens=MAX_OUTPUT_TOKENS,
                timeout=90,
            )
            self._track_usage(response)
            return response.choices[0].message.content or ""
        except Exception as e:
            logger.exception("llm_generation_failed", model=self._model)
            raise LLMError(f"LLM generation failed: {e}") from e

    async def generate_stream(self, prompt: str, system: str = "") -> AsyncIterator[str]:
        """Yield answer tokens as they generate. Usage stats are not tracked here."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            response = await self._acompletion_with_retry(
                model=self._model,
                messages=messages,
                api_base=self._base_url,
                temperature=0.1,
                max_tokens=MAX_OUTPUT_TOKENS,
                timeout=90,
                stream=True,
            )
            async for chunk in response:
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta
        except Exception as e:
            logger.exception("llm_stream_failed", model=self._model)
            raise LLMError(f"LLM streaming failed: {e}") from e

    async def _acompletion_with_retry(self, **kwargs):
        """acompletion with exponential backoff on 429 and transient 5xx.

        Respects `Retry-After` header when present. Gives up after 4 attempts.
        """
        max_attempts = 4
        backoff = 2.0

        for attempt in range(1, max_attempts + 1):
            try:
                return await litellm.acompletion(**kwargs)
            except Exception as e:
                status = getattr(e, "status_code", None)
                retriable = (
                    status == 429
                    or (status is not None and 500 <= status < 600)
                    or isinstance(e, (litellm.APIConnectionError, litellm.Timeout))
                )
                if not retriable or attempt == max_attempts:
                    raise

                wait = backoff
                headers = getattr(getattr(e, "response", None), "headers", None)
                retry_after = headers.get("retry-after") if headers is not None else None
                if retry_after and str(retry_after).isdigit():
                    wait = float(retry_after)

                logger.warning(
                    "llm_throttled",
                    model=self._model,
                    status=status,
                    attempt=attempt,
                    wait_s=wait,
                )
                await asyncio.sleep(wait)
                backoff *= 2

    def _track_usage(self, response) -> None:
        try:
            u = response.usage
            self.usage.add(
                int(getattr(u, "prompt_tokens", 0) or 0),
                int(getattr(u, "completion_tokens", 0) or 0),
            )
        except AttributeError:
            pass

    async def generate_structured(
        self, prompt: str, system: str = "", response_format: dict | None = None
    ) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            kwargs: dict = {
                "model": self._model,
                "messages": messages,
                "api_base": self._base_url,
                "temperature": 0.1,
                "max_tokens": MAX_OUTPUT_TOKENS,
                "timeout": 90,
            }
            if response_format:
                kwargs["response_format"] = response_format

            response = await self._acompletion_with_retry(**kwargs)
            self._track_usage(response)
            return response.choices[0].message.content or ""
        except Exception as e:
            logger.exception("llm_structured_generation_failed", model=self._model)
            raise LLMError(f"LLM structured generation failed: {e}") from e
