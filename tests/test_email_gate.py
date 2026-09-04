"""The email send gate: nothing transmits unless EMAIL_MODE=send."""

import smtplib

import pytest

from grad_assistant.email.inbox import InboxEmail
from grad_assistant.email.sender import SmtpSender


def _email() -> InboxEmail:
    return InboxEmail(
        uid=b"1",
        from_addr="student@example.com",
        subject="GPA question",
        body="What GPA do I need?",
        message_id="<x@example.com>",
    )


def test_sender_refuses_in_draft_mode(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("SMTP must never be touched in draft mode")

    monkeypatch.setattr(smtplib, "SMTP", boom)
    sender = SmtpSender(host="smtp.example.com", username="u", password="p", mode="draft")
    with pytest.raises(RuntimeError, match="EMAIL_MODE"):
        sender.send_reply(_email(), "answer", [])


def test_sender_refuses_by_default(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    sender = SmtpSender(host="smtp.example.com", username="u", password="p")
    with pytest.raises(RuntimeError):
        sender.send_reply(_email(), "answer", [])


def test_build_replier_has_no_sender_in_draft_mode(monkeypatch):
    from scripts_importer import load_script

    autoreply = load_script("email_autoreply")
    monkeypatch.setenv("EMAIL_MODE", "draft")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    replier = autoreply._build_replier("imap.example.com", "u", "p")
    assert replier._sender is None


def test_build_replier_has_no_sender_when_mode_unset(monkeypatch):
    from scripts_importer import load_script

    autoreply = load_script("email_autoreply")
    monkeypatch.delenv("EMAIL_MODE", raising=False)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    replier = autoreply._build_replier("imap.example.com", "u", "p")
    assert replier._sender is None


def test_build_replier_arms_sender_only_in_send_mode(monkeypatch):
    from scripts_importer import load_script

    autoreply = load_script("email_autoreply")
    monkeypatch.setenv("EMAIL_MODE", "send")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    replier = autoreply._build_replier("imap.example.com", "u", "p")
    assert replier._sender is not None
    assert replier._sender.mode == "send"


def test_signature_never_contains_the_account_address(monkeypatch):
    from scripts_importer import load_script

    autoreply = load_script("email_autoreply")
    monkeypatch.delenv("REPLY_SIGNATURE", raising=False)
    monkeypatch.setenv("EMAIL_MODE", "draft")
    replier = autoreply._build_replier("imap.example.com", "someone@gmail.com", "p")
    assert "someone@gmail.com" not in replier._drafter.signature
