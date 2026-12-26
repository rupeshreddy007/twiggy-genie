"""Account emails, sent through Brevo's HTTPS API (Render's free plan blocks SMTP)."""

import logging
import time
from html import escape
from pathlib import Path

import httpx
from fastapi import HTTPException

from .config import settings

log = logging.getLogger("twiggy.mail")


def require_mail() -> None:
    if not (settings.dev_mail_dir or (settings.brevo_api_key and settings.mail_from)):
        raise HTTPException(503, "Email isn't set up on this server yet, so this can't work.")


async def send(to: str, subject: str, lines: list[str], code: str | None = None) -> None:
    """Runs after the response, so timing doesn't reveal who has an account. Never raises."""
    body = "\n\n".join([*lines[:1], *([code] if code else []), *lines[1:]])
    if not settings.brevo_api_key:  # local development and tests: a file instead of an email
        folder = Path(settings.dev_mail_dir)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{time.time_ns()}.txt").write_text(f"To: {to}\nSubject: {subject}\n\n{body}\n")
        return
    big = f'<p style="font-size:32px;font-weight:700;letter-spacing:6px">{code}</p>' if code else ""
    first, *rest = [f"<p>{escape(line)}</p>" for line in lines]
    html = (
        '<div style="font-family:Arial,sans-serif;font-size:16px;max-width:480px">'
        f"<h2>twiggy</h2>{first}{big}{''.join(rest)}</div>"
    )
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            reply = await http.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": settings.brevo_api_key},
                json={
                    "sender": {"name": "Twiggy", "email": settings.mail_from},
                    "to": [{"email": to}], "subject": subject,
                    "htmlContent": html, "textContent": body,
                },
            )
        if reply.is_error:
            log.error("email refused: %s %s", reply.status_code, reply.text[:300])
    except httpx.HTTPError as e:
        log.error("email failed: %s", type(e).__name__)
