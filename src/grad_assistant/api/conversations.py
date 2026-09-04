"""In-memory conversation history for follow-up questions.

Bounded in both directions: turns per conversation and total conversations,
evicting least-recently-used. Process-local by design; history only needs to
survive a chat session, not a restart.
"""

from __future__ import annotations

import re
from collections import OrderedDict, deque

from attrs import define, field

# Words that refer back to earlier turns. Questions without any of these are
# self-contained and must not be rewritten; rewriting them drags the previous
# topic into a fresh question.
_ANAPHORIC = re.compile(
    r"\b(it|its|that|this|these|those|they|them|their|he|she|his|her"
    r"|one|same|more|again|also|too|another|the program|the course|the degree)\b"
    r"|^\s*(and|but|or|so|what about|how about)\b",
    re.IGNORECASE,
)


def needs_rewrite(message: str) -> bool:
    return bool(_ANAPHORIC.search(message))


@define
class ConversationStore:
    max_turns: int = 5
    max_conversations: int = 500
    _conversations: OrderedDict = field(factory=OrderedDict)

    def history(self, conversation_id: str) -> list[tuple[str, str]]:
        turns = self._conversations.get(conversation_id)
        if turns is None:
            return []
        self._conversations.move_to_end(conversation_id)
        return list(turns)

    def append(self, conversation_id: str, question: str, answer: str) -> None:
        turns = self._conversations.get(conversation_id)
        if turns is None:
            turns = deque(maxlen=self.max_turns)
            self._conversations[conversation_id] = turns
        turns.append((question, answer))
        self._conversations.move_to_end(conversation_id)
        while len(self._conversations) > self.max_conversations:
            self._conversations.popitem(last=False)
