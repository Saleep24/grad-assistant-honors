"""IMAP inbox reader — fetches unread emails from the coordinator inbox."""

from __future__ import annotations

import email
import imaplib
from email.header import decode_header
from email.message import Message

import structlog
from attrs import define, field

from grad_assistant.core.models import ChatMessage, MessageRole

logger = structlog.get_logger()


@define
class InboxEmail:
    """A single inbound email ready to be answered."""

    uid: bytes
    from_addr: str
    subject: str
    body: str
    message_id: str


@define
class ImapInbox:
    """Reads unseen emails from an IMAP mailbox.

    Adapter layer — swappable with Gmail API, Exchange, etc. by implementing
    the same fetch_unseen() / mark_seen() interface.
    """

    host: str
    username: str
    password: str
    folder: str = "INBOX"
    port: int = 993

    def fetch_unseen(self) -> list[InboxEmail]:
        with imaplib.IMAP4_SSL(self.host, self.port) as conn:
            conn.login(self.username, self.password)
            conn.select(self.folder)
            status, data = conn.search(None, "UNSEEN")
            if status != "OK" or not data or not data[0]:
                return []

            uids = data[0].split()
            emails: list[InboxEmail] = []
            for uid in uids:
                status, msg_data = conn.fetch(uid, "(RFC822)")
                if status != "OK":
                    continue
                raw = msg_data[0][1]
                msg = email.message_from_bytes(raw)
                emails.append(self._parse(uid, msg))
            logger.info("imap_fetch_unseen", count=len(emails))
            return emails

    def mark_seen(self, uid: bytes) -> None:
        with imaplib.IMAP4_SSL(self.host, self.port) as conn:
            conn.login(self.username, self.password)
            conn.select(self.folder)
            conn.store(uid, "+FLAGS", "\\Seen")

    def _parse(self, uid: bytes, msg: Message) -> InboxEmail:
        return InboxEmail(
            uid=uid,
            from_addr=msg.get("From", ""),
            subject=_decode(msg.get("Subject", "")),
            body=_extract_body(msg),
            message_id=msg.get("Message-ID", ""),
        )


def _decode(text: str) -> str:
    if not text:
        return ""
    parts = decode_header(text)
    decoded = []
    for content, encoding in parts:
        if isinstance(content, bytes):
            decoded.append(content.decode(encoding or "utf-8", errors="replace"))
        else:
            decoded.append(content)
    return "".join(decoded)


def _extract_body(msg: Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition", "")):
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        return ""
    payload = msg.get_payload(decode=True)
    if payload:
        return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    return ""
