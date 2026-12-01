"""Sending the only e-mail the site ever sends: the link to choose a new password."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

log = logging.getLogger("convertirdoc.mail")


def send(cfg, to: str, subject: str, body: str) -> bool:
    if not cfg.smtp_ready:
        return False
    msg = EmailMessage()
    msg["From"] = cfg.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        context = ssl.create_default_context()
        if cfg.SMTP_PORT == 465:
            server = smtplib.SMTP_SSL(cfg.SMTP_HOST, cfg.SMTP_PORT, timeout=20, context=context)
        else:
            server = smtplib.SMTP(cfg.SMTP_HOST, cfg.SMTP_PORT, timeout=20)
            server.starttls(context=context)
        with server:
            if cfg.SMTP_USER:
                server.login(cfg.SMTP_USER, cfg.SMTP_PASSWORD)
            server.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException):
        log.exception("e-mail could not be sent")
        return False
