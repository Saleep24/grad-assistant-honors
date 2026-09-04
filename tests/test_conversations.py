"""ConversationStore bounds: turns per conversation and total conversations."""

from grad_assistant.api.conversations import ConversationStore


def test_history_round_trip():
    store = ConversationStore()
    assert store.history("c1") == []
    store.append("c1", "q1", "a1")
    store.append("c1", "q2", "a2")
    assert store.history("c1") == [("q1", "a1"), ("q2", "a2")]


def test_turns_are_bounded():
    store = ConversationStore(max_turns=3)
    for i in range(10):
        store.append("c1", f"q{i}", f"a{i}")
    history = store.history("c1")
    assert len(history) == 3
    assert history[0] == ("q7", "a7")


def test_conversations_are_bounded_lru():
    store = ConversationStore(max_conversations=2)
    store.append("old", "q", "a")
    store.append("mid", "q", "a")
    store.history("old")  # touch: old becomes most recently used
    store.append("new", "q", "a")
    assert store.history("mid") == []
    assert store.history("old") != []
    assert store.history("new") != []


def test_needs_rewrite_only_for_referring_messages():
    from grad_assistant.api.conversations import needs_rewrite

    assert needs_rewrite("Can I take it more than once?")
    assert needs_rewrite("What about part-time students?")
    assert needs_rewrite("And how do I apply to that program?")
    assert not needs_rewrite("What is CSC 898?")
    assert not needs_rewrite("How many credit hours does the Computer Science PhD require?")
    assert not needs_rewrite("Do international students need to submit TOEFL or IELTS scores?")
