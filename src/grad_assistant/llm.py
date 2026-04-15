"""LiteLLM-backed LLM provider — supports any model backend via config."""

from __future__ import annotations

import litellm
import structlog
from attrs import define, field

from grad_assistant.config import Settings
from grad_assistant.core.exceptions import LLMError
from grad_assistant.core.models import UsageStats

logger = structlog.get_logger()

litellm.suppress_debug_info = True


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
        self._base_url = self._settings.llm_base_url
        if self._settings.anthropic_api_key:
            litellm.api_key = self._settings.anthropic_api_key
        if self._settings.openai_api_key:
            litellm.openai_key = self._settings.openai_api_key

    async def generate(self, prompt: str, system: str = "") -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            response = await litellm.acompletion(
                model=self._model,
                messages=messages,
                api_base=self._base_url,
                temperature=0.1,
                max_tokens=1024,
            )
            self._track_usage(response)
            return response.choices[0].message.content or ""
        except Exception as e:
            logger.exception("llm_generation_failed", model=self._model)
            raise LLMError(f"LLM generation failed: {e}") from e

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
                "max_tokens": 1024,
            }
            if response_format:
                kwargs["response_format"] = response_format

            response = await litellm.acompletion(**kwargs)
            return response.choices[0].message.content or ""
        except Exception as e:
            logger.exception("llm_structured_generation_failed", model=self._model)
            raise LLMError(f"LLM structured generation failed: {e}") from e
