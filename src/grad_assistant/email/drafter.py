"""SMTP-based reply drafter — saves drafts (does not auto-send).

Intentionally saves to the Drafts folder rather than sending. A human coordinator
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


@define
class DraftReplyComposer:
    """Composes reply emails and appends them to the Drafts IMAP folder.

    Auto-detects the provider's drafts folder via IMAP special-use flags
    (e.g. Gmail uses '[Gmail]/Drafts', Outlook uses 'Drafts').
    Override by passing drafts_folder= explicitly.
    """

    host: str
    username: str
    password: str
    drafts_folder: str | None = None  # None → auto-detect
    signature: str = ""  # appended after the LLM answer (optional)
    port: int = 993

    def draft_reply(self, original: InboxEmail, answer_text: str, sources: list[str]) -> None:
        body = answer_text
        if sources:
            body += "\n\nReferences:\n" + "\n".join(f"- {s}" for s in sources)
        if self.signature:
            body += "\n\n" + self.signature.strip()

        reply = MIMEText(body, "plain", "utf-8")
        reply["From"] = self.username
        reply["To"] = original.from_addr
        reply["Subject"] = _reply_subject(original.subject)
        reply["Date"] = formatdate(localtime=True)
        reply["Message-ID"] = make_msgid()
        if original.message_id:
            reply["In-Reply-To"] = original.message_id
            reply["References"] = original.message_id

        folder = self._resolve_drafts_folder()
        self._save_to_drafts(folder, reply.as_bytes())
        logger.info("draft_saved", folder=folder, to=original.from_addr, subject=reply["Subject"])

    def _resolve_drafts_folder(self) -> str:
        if self.drafts_folder:
            return self.drafts_folder

        with imaplib.IMAP4_SSL(self.host, self.port) as conn:
            conn.login(self.username, self.password)
            status, folders = conn.list()
            if status != "OK" or not folders:
                return "Drafts"

            for raw in folders:
                line = raw.decode() if isinstance(raw, bytes) else raw
                # Format: (flags) "delimiter" "folder-name"
                if r"\Drafts" in line:
                    # Extract the quoted folder name at the end
                    parts = line.rsplit('"', 2)
                    if len(parts) >= 2:
                        return parts[-2]
        return "Drafts"

    def _save_to_drafts(self, folder: str, raw_message: bytes) -> None:
        with imaplib.IMAP4_SSL(self.host, self.port) as conn:
            conn.login(self.username, self.password)
            status, response = conn.append(
                folder,
                r"(\Draft)",
                imaplib.Time2Internaldate(time.time()),
                raw_message,
            )
            if status != "OK":
                raise RuntimeError(
                    f"IMAP APPEND to {folder!r} failed: {status} {response!r}"
                )


def _reply_subject(original: str) -> str:
    if original.lower().startswith("re:"):
        return original
    return f"Re: {original}" if original else "Re: your inquiry"
