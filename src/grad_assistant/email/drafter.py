"""SMTP-based reply drafter — saves drafts (does not auto-send).

Intentionally saves to Drafts folder rather than sending. A human coordinator
reviews and clicks send. This is the safety-first design for MVP deployment.
"""

from __future__ import annotations

import imaplib
import time
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid

import structlog
from attrs import define

from grad_assistant.email.inbox import InboxEmail

logger = structlog.get_logger()


_SIGNATURE = """

---
This reply was drafted by the USM Graduate Admissions Assistant (AI).
Please review before sending.

Graduate School
The University of Southern Mississippi
graduatestudies@usm.edu | (601) 266-4369
"""


@define
class DraftReplyComposer:
    """Composes reply emails and appends them to the Drafts IMAP folder."""

    host: str
    username: str
    password: str
    drafts_folder: str = "Drafts"
    port: int = 993

    def draft_reply(self, original: InboxEmail, answer_text: str, sources: list[str]) -> None:
        body = answer_text
        if sources:
            body += "\n\nReferences:\n" + "\n".join(f"- {s}" for s in sources)
        body += _SIGNATURE

        reply = MIMEText(body, "plain", "utf-8")
        reply["From"] = self.username
        reply["To"] = original.from_addr
        reply["Subject"] = _reply_subject(original.subject)
        reply["Date"] = formatdate(localtime=True)
        reply["Message-ID"] = make_msgid()
        if original.message_id:
            reply["In-Reply-To"] = original.message_id
            reply["References"] = original.message_id

        self._save_to_drafts(reply.as_bytes())
        logger.info("draft_saved", to=original.from_addr, subject=reply["Subject"])

    def _save_to_drafts(self, raw_message: bytes) -> None:
        with imaplib.IMAP4_SSL(self.host, self.port) as conn:
            conn.login(self.username, self.password)
            conn.append(
                self.drafts_folder,
                r"(\Draft)",
                imaplib.Time2Internaldate(time.time()),
                raw_message,
            )


def _reply_subject(original: str) -> str:
    if original.lower().startswith("re:"):
        return original
    return f"Re: {original}" if original else "Re: your inquiry"
