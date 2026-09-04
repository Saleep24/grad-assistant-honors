"""Retry behavior of the LiteLLM provider: 429/5xx retry, 4xx fail fast."""

import asyncio

import litellm
import pytest

from grad_assistant.config import Settings
from grad_assistant.llm import LiteLLMProvider


class _HttpError(Exception):
    def __init__(self, status_code):
        self.status_code = status_code


def _provider() -> LiteLLMProvider:
    return LiteLLMProvider(Settings(llm_model="gemini/test", llm_base_url=None))


def _response(text="ok"):
    class Msg:
        content = text

    class Choice:
        message = Msg()

    class Resp:
        choices = [Choice()]
        usage = None

    return Resp()


async def test_retries_429_then_succeeds(monkeypatch):
    calls = {"n": 0}

    async def fake_acompletion(**kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _HttpError(429)
        return _response()

    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    result = await _provider()._acompletion_with_retry(model="m", messages=[])
    assert result.choices[0].message.content == "ok"
    assert calls["n"] == 3
    assert sleeps == [2.0, 4.0]


async def test_retries_500(monkeypatch):
    calls = {"n": 0}

    async def fake_acompletion(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _HttpError(500)
        return _response()

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    monkeypatch.setattr(asyncio, "sleep", lambda s: _noop())

    result = await _provider()._acompletion_with_retry(model="m", messages=[])
    assert result is not None
    assert calls["n"] == 2


async def test_400_fails_immediately(monkeypatch):
    calls = {"n": 0}

    async def fake_acompletion(**kwargs):
        calls["n"] += 1
        raise _HttpError(400)

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)

    with pytest.raises(_HttpError):
        await _provider()._acompletion_with_retry(model="m", messages=[])
    assert calls["n"] == 1


async def test_gives_up_after_four_attempts(monkeypatch):
    calls = {"n": 0}

    async def fake_acompletion(**kwargs):
        calls["n"] += 1
        raise _HttpError(429)

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    monkeypatch.setattr(asyncio, "sleep", lambda s: _noop())

    with pytest.raises(_HttpError):
        await _provider()._acompletion_with_retry(model="m", messages=[])
    assert calls["n"] == 4


async def test_honors_numeric_retry_after(monkeypatch):
    class _Resp:
        headers = {"retry-after": "7"}

    class _ThrottledError(Exception):
        status_code = 429
        response = _Resp()

    calls = {"n": 0}

    async def fake_acompletion(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _ThrottledError()
        return _response()

    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    await _provider()._acompletion_with_retry(model="m", messages=[])
    assert sleeps == [7.0]


async def _noop():
    return None
