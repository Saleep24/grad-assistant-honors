"""SMTP sender — actually sends reply emails.

Use only when you're confident in the agent's output quality.
For safety-first deployments, use DraftReplyComposer instead.
"""

from __future__ import annotations

import smtplib
from email.mime.text import MIMEText
from email.utils import formatdate, getaddresses, make_msgid

import structlog
from attrs import define

from grad_assistant.email.inbox import InboxEmail

logger = structlog.get_logger()


@define
class SmtpSender:
    """Sends reply emails via SMTP with proper threading headers.

    Defaults to Gmail SMTP settings — override host/port for other providers.
    For Gmail, use an app-specific password (not your account password).
    """

    host: str
    username: str
    password: str
    port: int = 587
    bcc: str | None = None  # optional copy of every reply for audit trail
    signature: str = ""     # appended after the LLM answer (optional)
    mode: str = "draft"     # EMAIL_MODE: only "send" permits transmission

    def send_reply(self, original: InboxEmail, answer_text: str, sources: list[str]) -> None:
        if self.mode != "send":
            raise RuntimeError(
                f"refusing to send: EMAIL_MODE is not 'send' (got {self.mode!r})"
            )
        body = answer_text
        if sources:
            body += "\n\nReferences:\n" + "\n".join(f"- {s}" for s in sources)
        if self.signature:
            body += "\n\n" + self.signature.strip()

        msg = MIMEText(body, "plain", "utf-8")
        msg["From"] = self.username
        msg["To"] = original.from_addr
        msg["Subject"] = _reply_subject(original.subject)
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid()

        if original.message_id:
            msg["In-Reply-To"] = original.message_id
            msg["References"] = original.message_id

        # Extract bare email addresses — SMTP envelope recipients must NOT
        # include display names like "Name <addr>".
        recipients = [addr for _, addr in getaddresses([original.from_addr]) if addr]
        if self.bcc:
            msg["Bcc"] = self.bcc
            recipients.extend(addr for _, addr in getaddresses([self.bcc]) if addr)

        with smtplib.SMTP(self.host, self.port) as smtp:
            smtp.starttls()
            smtp.login(self.username, self.password)
            # Pass explicit from/to so headers with display names don't leak into the envelope
            smtp.send_message(msg, from_addr=self.username, to_addrs=recipients)

        logger.info(
            "email_sent",
            to=original.from_addr,
            subject=msg["Subject"],
            bcc=bool(self.bcc),
        )


def _reply_subject(original: str) -> str:
    if original.lower().startswith("re:"):
        return original
    return f"Re: {original}" if original else "Re: your inquiry"
