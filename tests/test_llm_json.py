"""parse_llm_json: strict JSON, code fences, embedded prose, garbage."""

from grad_assistant.core.llm_json import parse_llm_json


def test_plain_json():
    assert parse_llm_json('{"is_faithful": true, "unsupported_claims": []}') == {
        "is_faithful": True,
        "unsupported_claims": [],
    }


def test_code_fenced_json():
    assert parse_llm_json('```json\n{"is_match": false, "reason": "x"}\n```') == {
        "is_match": False,
        "reason": "x",
    }


def test_json_embedded_in_prose():
    text = 'Sure! {"is_faithful": false, "unsupported_claims": ["a"]} hope that helps'
    assert parse_llm_json(text) == {"is_faithful": False, "unsupported_claims": ["a"]}


def test_free_text_returns_none():
    assert parse_llm_json("UNFAITHFUL") is None


def test_non_object_returns_none():
    assert parse_llm_json("[1, 2]") is None


def test_empty_returns_none():
    assert parse_llm_json("") is None
