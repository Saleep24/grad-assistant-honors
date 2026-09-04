"""Cache policy: what may be cached, for how long, keyed by which program."""

import pytest

from grad_assistant.retrieval.cache_policy import (
    classify_ttl,
    extract_program,
    is_cacheable,
    ttl_seconds,
)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("How much is graduate tuition per credit hour?", "volatile"),
        ("What are the application fees?", "volatile"),
        ("What does the CS PhD cost?", "volatile"),
        ("What is the application deadline for fall admission?", "volatile"),
        ("Is the program still open for fall?", "volatile"),
        ("What is my application status?", "volatile"),
        ("Is the GRE required for the CS MS?", "semi"),
        ("What are the admission requirements?", "semi"),
        ("What funding is available for graduate students?", "semi"),
        ("What is CSC 898?", "stable"),
        ("Who serves on a doctoral committee?", "stable"),
    ],
)
def test_classify_ttl(question, expected):
    assert classify_ttl(question) == expected


def test_email_channel_is_never_cacheable():
    assert not is_cacheable("What is CSC 898?", "email", "stable", min_length=5)


def test_volatile_is_never_cacheable():
    assert not is_cacheable("What is the deadline?", "web", "volatile", min_length=5)


def test_short_questions_are_not_cacheable():
    assert not is_cacheable("GPA?", "web", "stable", min_length=15)


def test_normal_web_question_is_cacheable():
    assert is_cacheable("Who serves on a doctoral committee?", "web", "stable", min_length=15)


@pytest.mark.parametrize(
    ("question", "slug"),
    [
        ("What GPA does the Computer Science PhD require?", "cs_phd"),
        ("Tell me about the CS master's program", "cs_ms"),
        ("psychology phd requirements", "psych_phd"),
        ("Is the MBA online?", "mba"),
        ("What is CSC 898?", None),
        ("computer science", None),
    ],
)
def test_extract_program(question, slug):
    assert extract_program(question) == slug


def test_ttl_seconds():
    assert ttl_seconds("stable", stable=100, semi=10) == 100
    assert ttl_seconds("semi", stable=100, semi=10) == 10
    assert ttl_seconds("volatile", stable=100, semi=10) == 0
