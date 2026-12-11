"""Mail the owner that a scheduled workflow failed, through the project's own SMTP account.

Run by the workflows on failure. Without PHARMAVIQUE_ALERT_EMAIL it does nothing and exits 0, so
the red job stays the only signal (the owner's choice until the secret is added). It sends the run
address and the first part of ATTENTION.md when one exists; never a log, never a secret.
"""

from __future__ import annotations

import os
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path

ATTENTION = Path("data/refresh/ATTENTION.md")
MAX_ATTENTION_CHARS = 4000


def build_message(env: dict[str, str], attention: str | None) -> EmailMessage:
    workflow = env.get("WORKFLOW_NAME", "a workflow")
    body = f"{workflow} failed: {env['RUN_URL']}\n"
    if attention:
        body += "\n" + attention[:MAX_ATTENTION_CHARS]
    message = EmailMessage()
    message["Subject"] = f"Pharmavique: {workflow} failed"
    message["From"] = env["PHARMAVIQUE_EMAIL_FROM"]
    message["To"] = env["PHARMAVIQUE_ALERT_EMAIL"]
    message.set_content(body)
    return message


def main(env: dict[str, str]) -> int:
    if not env.get("PHARMAVIQUE_ALERT_EMAIL"):
        print("PHARMAVIQUE_ALERT_EMAIL is not set: no alert e-mail, the red job is the alert")
        return 0
    attention = ATTENTION.read_text(encoding="utf-8") if ATTENTION.exists() else None
    message = build_message(env, attention)
    port = int(env.get("PHARMAVIQUE_SMTP_PORT") or 587)
    with smtplib.SMTP(env["PHARMAVIQUE_SMTP_HOST"], port, timeout=30) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if env.get("PHARMAVIQUE_SMTP_USERNAME"):
            smtp.login(env["PHARMAVIQUE_SMTP_USERNAME"], env["PHARMAVIQUE_SMTP_PASSWORD"])
        smtp.send_message(message)
    print("alert e-mail sent")
    return 0


if __name__ == "__main__":
    sys.exit(main(dict(os.environ)))
