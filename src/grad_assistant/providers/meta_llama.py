"""Meta Llama API provider — direct HTTP client for api.llama.com.

Implements the LLMProvider protocol. Used when LLM_MODEL starts with 'meta/'.
The Llama API uses OpenAI-style requests but a non-OpenAI response format
(`completion_message.content.text`), so we can't use LiteLLM's generic wrapper.
"""

from __future__ import annotations

import httpx
import structlog
from attrs import define, field

from grad_assistant.config import Settings
from grad_assistant.core.exceptions import LLMError

logger = structlog.get_logger()

_API_URL = "https://api.llama.com/v1/chat/completions"


@define
class MetaLlamaProvider:
    """Calls api.llama.com directly. Satisfies the LLMProvider protocol."""

    _settings: Settings
    _model: str = field(init=False)
    _api_key: str = field(init=False)

    def __attrs_post_init__(self) -> None:
        if not self._settings.llama_api_key:
            raise LLMError("LLAMA_API_KEY is required for Meta Llama provider")
        self._api_key = self._settings.llama_api_key
        # Strip "meta/" prefix — the API uses bare model names
        self._model = self._settings.llm_model.removeprefix("meta/")

    async def generate(self, prompt: str, system: str = "") -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload = {"model": self._model, "messages": messages}
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }

        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(_API_URL, json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as e:
            logger.exception("meta_llama_request_failed", model=self._model)
            raise LLMError(f"Meta Llama request failed: {e}") from e

        try:
            return data["completion_message"]["content"]["text"]
        except (KeyError, TypeError) as e:
            logger.exception("meta_llama_parse_failed", response=data)
            raise LLMError(f"Unexpected Meta Llama response shape: {e}") from e

    async def generate_structured(
        self, prompt: str, system: str = "", response_format: dict | None = None
    ) -> str:
        # Meta Llama API doesn't support structured output natively — fall back to plain generate
        return await self.generate(prompt, system)
