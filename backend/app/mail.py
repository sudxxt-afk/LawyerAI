"""Outbound e-mail (SMTP).

No credentials are hardcoded: everything comes from env (SMTP_HOST /
SMTP_PORT / SMTP_USER / SMTP_PASSWORD / SMTP_FROM). Until SMTP is
configured, password reset is honestly unavailable (503) — the endpoint
never pretends a letter was sent. See routers/auth.py.
"""
import logging
import smtplib
from email.message import EmailMessage

from . import config

logger = logging.getLogger("lawyerai.mail")


def smtp_configured() -> bool:
    """True only when a host and a sender address are configured."""
    return bool(config.SMTP_HOST and config.SMTP_FROM)


def send_email(to: str, subject: str, text: str) -> bool:
    """Send a plain-text e-mail. Returns False (never raises) when SMTP
    is unconfigured or the send fails; the failure is logged."""
    if not smtp_configured():
        logger.warning("mail: SMTP not configured, not sending to %s", to)
        return False
    msg = EmailMessage()
    msg["From"] = config.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    try:
        if config.SMTP_PORT == 465:
            server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT,
                                      timeout=15)
        else:
            server = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT,
                                  timeout=15)
            if config.SMTP_USE_TLS:
                server.starttls()
        with server:
            if config.SMTP_USER:
                server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.send_message(msg)
        return True
    except Exception:
        logger.exception("mail: failed to send email to %s", to)
        return False


RESET_SUBJECT = "LawyerAI: код для восстановления пароля"


def send_reset_code(to: str, code: str) -> bool:
    """Password-reset code e-mail (10 min TTL, see routers/auth.py)."""
    body = (
        f"Ваш код для восстановления пароля в LawyerAI: {code}\n\n"
        "Код действует 10 минут. Если вы не запрашивали сброс пароля, "
        "просто проигнорируйте это письмо."
    )
    return send_email(to, RESET_SUBJECT, body)
