"""Official Python client for the RoutMe messaging API."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import random
import time
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import urllib.error
import urllib.request

__all__ = [
    "Vive",
    "Message",
    "ViveError",
    "ViveAuthError",
    "ViveRateLimitError",
    "ViveValidationError",
    "verify_webhook_signature",
    "parse_webhook",
]

DEFAULT_BASE_URL = "https://api.routme.io"


class ViveError(Exception):
    """Every non-2xx response from the API."""

    def __init__(
        self,
        status: int,
        message: str,
        fields: Mapping[str, str] | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.fields = dict(fields or {})
        self.code = self.fields.get("reason")
        self.request_id = request_id

    @property
    def retryable(self) -> bool:
        """Retrying this exact request may succeed."""
        return self.status == 429 or self.status >= 500


class ViveAuthError(ViveError):
    pass


class ViveRateLimitError(ViveError):
    pass


class ViveValidationError(ViveError):
    pass


@dataclass(frozen=True)
class Message:
    id: str
    conversation_id: str
    direction: str
    kind: str
    category: str
    template_name: str
    body: str
    wa_message_id: str
    status: str
    error: str
    created_at: str
    raw: Mapping[str, Any]

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> "Message":
        return cls(
            id=d.get("id", ""),
            conversation_id=d.get("conversationId", ""),
            direction=d.get("direction", ""),
            kind=d.get("kind", ""),
            category=d.get("category", ""),
            template_name=d.get("templateName", ""),
            body=d.get("body", ""),
            wa_message_id=d.get("waMessageId", ""),
            status=d.get("status", ""),
            error=d.get("error", ""),
            created_at=d.get("createdAt", ""),
            raw=d,
        )


class Vive:
    """
    Client for the RoutMe messaging API.

        vive = Vive()                       # reads VIVE_API_KEY
        vive.send_text(to="15551234567", text="Hello from RoutMe!")
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        key = api_key or os.environ.get("VIVE_API_KEY")
        if not key:
            raise ValueError("Vive: an API key is required — pass api_key or set VIVE_API_KEY.")
        self.api_key = key
        self.base_url = (base_url or os.environ.get("VIVE_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries

    def send_text(self, *, to: str, text: str, idempotency_key: str | None = None) -> Message:
        """
        Send a free-form text message.

        WhatsApp only delivers these inside the 24-hour service window, which opens when
        the contact messages you. Outside it, use :meth:`send_template`.
        """
        return self._send({"to": to, "type": "text", "text": text}, idempotency_key)

    def send_template(
        self,
        *,
        to: str,
        template_name: str,
        template_language: str | None = None,
        template_params: Sequence[str] | None = None,
        category: str | None = None,
        idempotency_key: str | None = None,
    ) -> Message:
        """Send an approved template. Deliverable at any time, in or out of the window."""
        body: dict[str, Any] = {"to": to, "type": "template", "templateName": template_name}
        if template_language:
            body["templateLanguage"] = template_language
        if template_params:
            body["templateParams"] = list(template_params)
        if category:
            body["category"] = category
        return self._send(body, idempotency_key)

    def send_media(
        self,
        *,
        to: str,
        type: str,
        media_url: str | None = None,
        media_id: str | None = None,
        caption: str | None = None,
        filename: str | None = None,
        idempotency_key: str | None = None,
    ) -> Message:
        """Send an image, video, audio clip, document, or sticker."""
        body: dict[str, Any] = {"to": to, "type": type}
        for key, value in (
            ("mediaUrl", media_url), ("mediaId", media_id),
            ("caption", caption), ("filename", filename),
        ):
            if value:
                body[key] = value
        return self._send(body, idempotency_key)

    def send_buttons(
        self,
        *,
        to: str,
        text: str,
        buttons: Sequence[Mapping[str, str]],
        header: str | None = None,
        footer: str | None = None,
        idempotency_key: str | None = None,
    ) -> Message:
        """
        Up to three quick-reply buttons.

        Each button is ``{"id": "...", "title": "..."}``. The tapped button's ``id`` comes
        back on the ``message.received`` webhook as ``replyId`` — route on that, not the
        title, which stops being unique the moment two buttons read the same.
        """
        body: dict[str, Any] = {"to": to, "type": "buttons", "text": text, "buttons": list(buttons)}
        if header:
            body["header"] = header
        if footer:
            body["footer"] = footer
        return self._send(body, idempotency_key)

    def send_list(
        self,
        *,
        to: str,
        text: str,
        sections: Sequence[Mapping[str, Any]],
        button_text: str | None = None,
        header: str | None = None,
        footer: str | None = None,
        idempotency_key: str | None = None,
    ) -> Message:
        """A list picker. WhatsApp allows at most ten rows across all sections."""
        body: dict[str, Any] = {"to": to, "type": "list", "text": text, "sections": list(sections)}
        if button_text:
            body["buttonText"] = button_text
        if header:
            body["header"] = header
        if footer:
            body["footer"] = footer
        return self._send(body, idempotency_key)

    def send_cta(
        self,
        *,
        to: str,
        text: str,
        cta_url: str,
        cta_text: str | None = None,
        idempotency_key: str | None = None,
    ) -> Message:
        """A message with a button that opens a URL."""
        body: dict[str, Any] = {"to": to, "type": "cta_url", "text": text, "ctaUrl": cta_url}
        if cta_text:
            body["ctaText"] = cta_text
        return self._send(body, idempotency_key)

    def send_location(
        self,
        *,
        to: str,
        latitude: float,
        longitude: float,
        location_name: str | None = None,
        location_address: str | None = None,
        idempotency_key: str | None = None,
    ) -> Message:
        body: dict[str, Any] = {"to": to, "type": "location", "latitude": latitude, "longitude": longitude}
        if location_name:
            body["locationName"] = location_name
        if location_address:
            body["locationAddress"] = location_address
        return self._send(body, idempotency_key)

    def react(self, *, to: str, react_to: str, emoji: str = "") -> Message:
        """React to a message. An empty emoji removes the reaction."""
        return self._send({"to": to, "type": "reaction", "reactTo": react_to, "emoji": emoji}, None)

    def _send(self, body: Mapping[str, Any], idempotency_key: str | None) -> Message:
        return Message.from_json(self._post("/v1/messages", body, idempotency_key))

    def _post(
        self, path: str, body: Mapping[str, Any], idempotency_key: str | None
    ) -> Mapping[str, Any]:
        payload = json.dumps(body).encode()
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "vive-python/1.1",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        last: ViveError | None = None
        for attempt in range(self.max_retries + 1):
            if attempt:
                time.sleep(_backoff(attempt))

            req = urllib.request.Request(
                self.base_url + path, data=payload, headers=headers, method="POST"
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as res:
                    envelope = json.loads(res.read().decode() or "{}")
                    if envelope.get("success") is not False:
                        return envelope.get("data") or {}
                    raise _to_error(res.status, envelope, res.headers.get("x-request-id"))
            except urllib.error.HTTPError as e:
                try:
                    envelope = json.loads(e.read().decode() or "{}")
                except Exception:
                    envelope = {}
                err = _to_error(e.code, envelope, e.headers.get("x-request-id"))
                if not err.retryable or attempt == self.max_retries:
                    raise err from None
                last = err
            except urllib.error.URLError as e:
                if attempt == self.max_retries:
                    raise ViveError(0, f"Vive: request failed — {e.reason}") from None

        raise last or ViveError(0, "Vive: request failed")


def _to_error(
    status: int, envelope: Mapping[str, Any], request_id: str | None
) -> ViveError:
    message = envelope.get("message") or f"Vive: request failed with status {status}"
    fields = envelope.get("errors") or {}
    if status in (401, 403):
        return ViveAuthError(status, message, fields, request_id)
    if status == 429:
        return ViveRateLimitError(status, message, fields, request_id)
    if 400 <= status < 500:
        return ViveValidationError(status, message, fields, request_id)
    return ViveError(status, message, fields, request_id)


def _backoff(attempt: int) -> float:
    return min(2 ** (attempt - 1), 8) + random.random() / 4


def verify_webhook_signature(
    raw_body: bytes | str, signature_header: str | None, signing_secret: str
) -> bool:
    """
    Verify the X-Vive-Signature header on an incoming webhook.

    Pass the raw request body — a re-serialized dict produces different bytes and will not
    match. Comparison is constant-time.
    """
    if not signature_header or not signing_secret:
        return False
    if isinstance(raw_body, str):
        raw_body = raw_body.encode()
    digest = hmac.new(signing_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature_header, f"sha256={digest}")


def parse_webhook(
    raw_body: bytes | str, signature_header: str | None, signing_secret: str
) -> Mapping[str, Any]:
    """Verify and parse a webhook. Raises ViveError if the signature does not match."""
    if not verify_webhook_signature(raw_body, signature_header, signing_secret):
        raise ViveError(400, "Vive: webhook signature verification failed")
    if isinstance(raw_body, bytes):
        raw_body = raw_body.decode()
    return json.loads(raw_body)
