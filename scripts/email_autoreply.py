#!/usr/bin/env python3
"""Email auto-reply loop — reads unread mail, runs through the agent, and
either DRAFTS or SENDS a reply based on EMAIL_MODE.

Modes (EMAIL_MODE):
    draft  (default)  — save reply to Drafts folder, coordinator reviews & sends
    send              — send reply directly (AUTO-REPLY, coordinator is CC'd via BCC)

Safety gates (always enforced):
    - Confidence threshold: low-confidence answers are skipped
    - Do-not-reply list: skip emails from domains/addresses in DO_NOT_REPLY
    - Mark-seen only on success: failures stay unread for retry

Required env vars:
    IMAP_HOST       — e.g. imap.gmail.com
    IMAP_USER       — mailbox (e.g. graduatestudies@usm.edu)
    IMAP_PASSWORD   — app password or OAuth token

Optional env vars:
    EMAIL_MODE            — "draft" (default) or "send"
    SMTP_HOST             — required if EMAIL_MODE=send (e.g. smtp.gmail.com)
    SMTP_PORT             — default 587
    SMTP_BCC              — optional, copies coordinator on every sent reply
    CONFIDENCE_THRESHOLD  — default 0.75
    POLL_INTERVAL         — default 300 (seconds)
    DO_NOT_REPLY          — comma-separated addresses/domains to skip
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

from grad_assistant.api.dependencies import get_agent
from grad_assistant.email.drafter import DraftReplyComposer
from grad_assistant.email.inbox import ImapInbox, InboxEmail
from grad_assistant.email.sender import SmtpSender

logger = structlog.get_logger()


class EmailReplier:
    """Strategy wrapper — drafts or sends based on configured mode."""

    def __init__(self, mode: str, drafter: DraftReplyComposer | None, sender: SmtpSender | None):
        self.mode = mode
        self.drafter = drafter
        self.sender = sender

    def reply(self, original: InboxEmail, answer: str, sources: list[str]) -> None:
        if self.mode == "send":
            if not self.sender:
                raise RuntimeError("EMAIL_MODE=send requires SMTP_HOST to be set")
            self.sender.send_reply(original, answer, sources)
        else:
            if not self.drafter:
                raise RuntimeError("drafter not configured")
            self.drafter.draft_reply(original, answer, sources)


def _is_allowlisted(email_addr: str, blocklist: list[str]) -> bool:
    """Return False if the address matches anything in the blocklist."""
    addr_lower = email_addr.lower()
    for entry in blocklist:
        if not entry:
            continue
        if entry in addr_lower:
            return False
    return True


async def handle_email(
    agent,
    replier: EmailReplier,
    inbox: ImapInbox,
    email: InboxEmail,
    threshold: float,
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

    if not answer or confidence < threshold:
        logger.info(
            "skipped_low_confidence",
            from_=email.from_addr,
            confidence=confidence,
            threshold=threshold,
        )
        return

    replier.reply(email, answer, sources)
    inbox.mark_seen(email.uid)
    logger.info("replied", mode=replier.mode, from_=email.from_addr, confidence=confidence)


def _compose_question(email: InboxEmail) -> str:
    parts = []
    if email.subject:
        parts.append(email.subject.strip())
    if email.body:
        parts.append(email.body.strip()[:2000])
    return "\n\n".join(parts)


def _build_replier(mode: str, imap_host: str, imap_user: str, imap_password: str) -> EmailReplier:
    drafter = DraftReplyComposer(
        host=imap_host,
        username=imap_user,
        password=imap_password,
    )

    sender: SmtpSender | None = None
    if mode == "send":
        smtp_host = os.environ.get("SMTP_HOST")
        if not smtp_host:
            raise RuntimeError("EMAIL_MODE=send requires SMTP_HOST env var")
        sender = SmtpSender(
            host=smtp_host,
            username=imap_user,
            password=imap_password,
            port=int(os.environ.get("SMTP_PORT", "587")),
            bcc=os.environ.get("SMTP_BCC") or None,
        )

    return EmailReplier(mode=mode, drafter=drafter, sender=sender)


async def main() -> None:
    host = os.environ["IMAP_HOST"]
    user = os.environ["IMAP_USER"]
    password = os.environ["IMAP_PASSWORD"]

    mode = os.environ.get("EMAIL_MODE", "draft").lower()
    if mode not in {"draft", "send"}:
        raise ValueError(f"EMAIL_MODE must be 'draft' or 'send', got {mode!r}")

    threshold = float(os.environ.get("CONFIDENCE_THRESHOLD", "0.75"))
    interval = int(os.environ.get("POLL_INTERVAL", "300"))
    blocklist = [
        s.strip().lower()
        for s in os.environ.get("DO_NOT_REPLY", "noreply,mailer-daemon,postmaster").split(",")
        if s.strip()
    ]

    inbox = ImapInbox(host=host, username=user, password=password)
    replier = _build_replier(mode, host, user, password)
    agent = get_agent()

    logger.info(
        "autoreply_started",
        mode=mode,
        host=host,
        user=user,
        threshold=threshold,
        blocklist=blocklist,
        poll_interval=interval,
    )

    while True:
        try:
            emails = inbox.fetch_unseen()
        except Exception:
            logger.exception("inbox_fetch_failed")
            emails = []

        for email in emails:
            try:
                await handle_email(agent, replier, inbox, email, threshold, blocklist)
            except Exception:
                logger.exception("handle_email_failed", from_=email.from_addr)

        await asyncio.sleep(interval)


if __name__ == "__main__":
    asyncio.run(main())
