#!/usr/bin/env python3
"""Email auto-reply loop with threshold-based routing.

For each unseen email, the agent computes a confidence score. The orchestrator
decides what to do based on thresholds:

    confidence >= SEND_THRESHOLD   → send reply directly (SMTP)
    otherwise                      → save reply as a draft for human review

The email is marked as seen in both cases so it isn't reprocessed.

Required env vars:
    IMAP_HOST, IMAP_USER, IMAP_PASSWORD

Optional env vars:
    EMAIL_MODE       — "draft" (default) or "send". Anything but "send" drafts only.
    SEND_THRESHOLD   — default 0.80 (confidence at/above which to auto-send)
    SMTP_HOST        — required if any reply would be auto-sent
    SMTP_PORT        — default 587
    SMTP_BCC         — optional; BCC every sent reply for audit
    POLL_INTERVAL    — default 30 (seconds)
    LOOKBACK_HOURS   — default 24
    REPLY_SIGNATURE  — text appended after the reply body (e.g. "Graduate Programs Office")
                       If unset, defaults to a generic assistant signature.
    DO_NOT_REPLY     — comma-separated substrings; skip senders matching any
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

# Block GPU probing before any ML imports
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")
os.environ.setdefault("ROCR_VISIBLE_DEVICES", "-1")
os.environ.setdefault("HIP_VISIBLE_DEVICES", "-1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import structlog

from grad_assistant.api.dependencies import get_agent, get_semantic_cache
from grad_assistant.email.drafter import DraftReplyComposer
from grad_assistant.email.inbox import ImapInbox, InboxEmail
from grad_assistant.email.sender import SmtpSender

logger = structlog.get_logger()


class EmailReplier:
    """Routes replies based on confidence threshold."""

    def __init__(
        self,
        drafter: DraftReplyComposer,
        sender: SmtpSender | None,
        send_threshold: float,
    ):
        self._drafter = drafter
        self._sender = sender
        self._send_threshold = send_threshold

    def reply(
        self,
        original: InboxEmail,
        answer: str,
        sources: list[str],
        confidence: float,
    ) -> str:
        if confidence >= self._send_threshold:
            if not self._sender:
                logger.warning(
                    "send_skipped_no_smtp",
                    confidence=confidence,
                    threshold=self._send_threshold,
                )
                self._drafter.draft_reply(original, answer, sources)
                return "drafted_no_smtp"
            self._sender.send_reply(original, answer, sources)
            return "sent"
        self._drafter.draft_reply(original, answer, sources)
        return "drafted"


def _is_allowlisted(email_addr: str, blocklist: list[str]) -> bool:
    addr_lower = email_addr.lower()
    return not any(entry and entry in addr_lower for entry in blocklist)


async def handle_email(
    agent,
    replier: EmailReplier,
    inbox: ImapInbox,
    email: InboxEmail,
    blocklist: list[str],
) -> None:
    if not _is_allowlisted(email.from_addr, blocklist):
        logger.info("skipped_blocklisted", from_=email.from_addr)
        inbox.mark_seen(email.uid)
        return

    logger.info("processing_email", from_=email.from_addr, subject=email.subject)

    question = _compose_question(email)
    result = await agent.ainvoke({"question": question, "retry_count": 0, "channel": "email"})
    answer = result.get("answer", "")
    confidence = result.get("confidence", 0.0)
    sources = result.get("sources", [])

    if not answer:
        logger.warning("empty_answer_skipped", from_=email.from_addr)
        inbox.mark_seen(email.uid)
        return

    action = replier.reply(email, answer, sources, confidence)
    inbox.mark_seen(email.uid)
    logger.info("handled", action=action, from_=email.from_addr, confidence=confidence)


def _compose_question(email: InboxEmail) -> str:
    parts = []
    if email.subject:
        parts.append(email.subject.strip())
    if email.body:
        parts.append(email.body.strip()[:2000])
    return "\n\n".join(parts)


def _build_replier(imap_host: str, imap_user: str, imap_password: str) -> EmailReplier:
    signature = os.environ.get(
        "REPLY_SIGNATURE", "Best regards,\nUSM Graduate Programs Assistant"
    ).strip()

    drafter = DraftReplyComposer(
        host=imap_host,
        username=imap_user,
        password=imap_password,
        signature=signature,
    )

    sender: SmtpSender | None = None
    email_mode = os.environ.get("EMAIL_MODE", "draft").strip().lower()
    smtp_host = os.environ.get("SMTP_HOST")
    if email_mode == "send" and smtp_host:
        bcc_raw = (os.environ.get("SMTP_BCC") or "").strip()
        # Defensive: reject anything that doesn't look like an email address
        # (dotenv doesn't always strip inline comments; empty after # = no BCC)
        bcc = bcc_raw if bcc_raw and "@" in bcc_raw and not bcc_raw.startswith("#") else None

        sender = SmtpSender(
            host=smtp_host,
            username=imap_user,
            password=imap_password,
            port=int(os.environ.get("SMTP_PORT", "587")),
            bcc=bcc,
            signature=signature,
            mode=email_mode,
        )

    send_threshold = float(os.environ.get("SEND_THRESHOLD", "0.80"))
    return EmailReplier(drafter=drafter, sender=sender, send_threshold=send_threshold)


async def main() -> None:
    host = os.environ["IMAP_HOST"]
    user = os.environ["IMAP_USER"]
    password = os.environ["IMAP_PASSWORD"]

    interval = int(os.environ.get("POLL_INTERVAL", "30"))
    lookback = os.environ.get("LOOKBACK_HOURS")
    blocklist = [
        s.strip().lower()
        for s in os.environ.get("DO_NOT_REPLY", "noreply,mailer-daemon,postmaster").split(",")
        if s.strip()
    ]

    inbox = ImapInbox(
        host=host,
        username=user,
        password=password,
        lookback_hours=int(lookback) if lookback else 24,
    )
    replier = _build_replier(host, user, password)
    agent = get_agent()
    await get_semantic_cache().ensure_ready()

    logger.info(
        "autoreply_started",
        host=host,
        user=user,
        send_threshold=replier._send_threshold,
        poll_interval=interval,
        smtp_configured=replier._sender is not None,
    )

    while True:
        try:
            emails = inbox.fetch_unseen()
        except Exception:
            logger.exception("inbox_fetch_failed")
            emails = []

        for email in emails:
            try:
                await handle_email(agent, replier, inbox, email, blocklist)
            except Exception:
                logger.exception("handle_email_failed", from_=email.from_addr)
                # Mark failed emails as seen so they don't retry forever on
                # every poll (which would burn API quota). The original email
                # is still in the inbox — a human can reprocess manually.
                try:
                    inbox.mark_seen(email.uid)
                except Exception:
                    logger.exception("mark_seen_after_failure_failed", from_=email.from_addr)

        await asyncio.sleep(interval)


if __name__ == "__main__":
    asyncio.run(main())
