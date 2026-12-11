"""Brevo transactional email over HTTPS.

Render's free plan blocks outbound SMTP, so Django's SMTP backend can never
reach a mail server from there. Brevo's API runs on port 443 and has a free
tier (300 emails/day), which is plenty for OTP codes. This is a drop-in Django
email backend, so the rest of the code keeps using django.core.mail.

Docs: https://developers.brevo.com/reference/send-transac-email
"""
import json
import logging
import urllib.error
import urllib.request
from email.utils import parseaddr

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)

BREVO_SEND_URL = "https://api.brevo.com/v3/smtp/email"


class BrevoError(Exception):
    pass


def _address(value):
    name, email = parseaddr(value)
    entry = {"email": email}
    if name:
        entry["name"] = name
    return entry


def build_payload(message):
    """Translate a Django EmailMessage into Brevo's JSON body."""
    payload = {
        "sender": _address(message.from_email or settings.DEFAULT_FROM_EMAIL),
        "to": [_address(addr) for addr in message.to],
        "subject": message.subject,
        "textContent": message.body,
    }
    if message.cc:
        payload["cc"] = [_address(addr) for addr in message.cc]
    if message.bcc:
        payload["bcc"] = [_address(addr) for addr in message.bcc]
    if message.reply_to:
        payload["replyTo"] = _address(message.reply_to[0])
    for content, mimetype in getattr(message, "alternatives", []) or []:
        if mimetype == "text/html":
            payload["htmlContent"] = content
    return payload


class BrevoEmailBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, api_key=None, timeout=None, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = api_key or settings.BREVO_API_KEY
        self.timeout = timeout or getattr(settings, "EMAIL_TIMEOUT", 15)

    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages:
            if not message.recipients():
                continue
            try:
                self._post(build_payload(message))
                sent += 1
            except Exception:
                if not self.fail_silently:
                    raise
                logger.exception("Brevo send failed for %s", message.to)
        return sent

    def _post(self, payload):
        request = urllib.request.Request(
            BREVO_SEND_URL,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "accept": "application/json",
                "content-type": "application/json",
                "api-key": self.api_key,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:500]
            raise BrevoError(f"Brevo API error {exc.code}: {body}") from exc
