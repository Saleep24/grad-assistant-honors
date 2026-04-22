#!/usr/bin/env python3
"""Email auto-reply loop — runs the agent against unread mail and saves drafts.

Design (human-in-the-loop, safety-first):
  1. Fetch unseen emails from coordinator inbox (IMAP)
  2. For each email, run the question through the agent
  3. If confidence >= threshold, save reply to Drafts folder
  4. Otherwise, leave for manual coordinator reply
  5. Mark email as seen only after successful draft

A human reviews and sends the drafts. Nothing leaves the outbox automatically.
Switch to direct send later once trust is established.

Env vars required:
  IMAP_HOST, IMAP_USER, IMAP_PASSWORD
  CONFIDENCE_THRESHOLD (default 0.75)
  POLL_INTERVAL (default 300 seconds)
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import structlog

from grad_assistant.api.dependencies import get_agent
from grad_assistant.email.drafter import DraftReplyComposer
from grad_assistant.email.inbox import ImapInbox, InboxEmail

logger = structlog.get_logger()


async def handle_email(agent, composer: DraftReplyComposer, inbox: ImapInbox,
                       email: InboxEmail, threshold: float) -> None:
    logger.info("processing_email", from_=email.from_addr, subject=email.subject)

    question = _compose_question(email)
    result = await agent.ainvoke({"question": question, "retry_count": 0})
    answer = result.get("answer", "")
    confidence = result.get("confidence", 0.0)
    sources = result.get("sources", [])

    if not answer or confidence < threshold:
        logger.info(
            "skipped_low_confidence",
            from_=email.from_addr,
            confidence=confidence,
            threshold=threshold,
        )
        return

    composer.draft_reply(email, answer, sources)
    inbox.mark_seen(email.uid)
    logger.info("drafted_and_marked_seen", from_=email.from_addr, confidence=confidence)


def _compose_question(email: InboxEmail) -> str:
    """Combine subject + body into a single question for the agent."""
    parts = []
    if email.subject:
        parts.append(email.subject.strip())
    if email.body:
        parts.append(email.body.strip()[:2000])
    return "\n\n".join(parts)


async def main() -> None:
    host = os.environ["IMAP_HOST"]
    user = os.environ["IMAP_USER"]
    password = os.environ["IMAP_PASSWORD"]
    threshold = float(os.environ.get("CONFIDENCE_THRESHOLD", "0.75"))
    interval = int(os.environ.get("POLL_INTERVAL", "300"))

    inbox = ImapInbox(host=host, username=user, password=password)
    composer = DraftReplyComposer(host=host, username=user, password=password)
    agent = get_agent()

    logger.info("autoreply_started", host=host, user=user, threshold=threshold)

    while True:
        try:
            emails = inbox.fetch_unseen()
        except Exception:
            logger.exception("inbox_fetch_failed")
            emails = []

        for email in emails:
            try:
                await handle_email(agent, composer, inbox, email, threshold)
            except Exception:
                logger.exception("handle_email_failed", from_=email.from_addr)

        await asyncio.sleep(interval)


if __name__ == "__main__":
    asyncio.run(main())
