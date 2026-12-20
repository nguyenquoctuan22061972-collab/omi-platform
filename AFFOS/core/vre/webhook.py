"""AFFOS-VRE-001 — Render-completion webhook: signature/auth verification + idempotent handling.

A webhook payload is UNTRUSTED until its signature is verified against the operator-configured secret
(HMAC-SHA256 over the raw body). A failed or missing signature raises WebhookSignatureError and the
event is never acted upon. Verified events are deduplicated by (job_id, status) so a provider retry does
not double-process a completion. No network, stdlib only.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from typing import Dict, Mapping, Optional, Set

from . import contracts
from .contracts import RenderEvent
from .errors import ValidationError, WebhookSignatureError

# Common header names providers use for an HMAC signature (operator confirms the real one from docs).
_SIGNATURE_HEADERS = ("X-Signature", "X-Webhook-Signature", "X-Creatomate-Signature", "Signature")


def _header(headers: Mapping[str, str], name: str) -> str:
    # Case-insensitive header lookup.
    lowered = {k.lower(): v for k, v in headers.items()}
    return lowered.get(name.lower(), "")


def extract_signature(headers: Mapping[str, str]) -> str:
    for h in _SIGNATURE_HEADERS:
        v = _header(headers, h)
        if v:
            return v.split("=", 1)[1] if "=" in v and v.split("=", 1)[0] in ("sha256", "hmac") else v
    return ""


def compute_signature(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, body: bytes, provided: str) -> bool:
    if not secret or not provided:
        return False
    expected = compute_signature(secret, body)
    return hmac.compare_digest(expected, provided.strip())


class WebhookVerifier:
    """Verify + parse render-completion webhooks; idempotent on (provider, job_id, status).

    `seen` is the deduplication store. Pass a SHARED set (e.g. a process-global) so dedup is effective
    ACROSS HTTP requests — a per-instance default set only dedups within one verifier instance. This
    process-local store is NOT durable across restarts or replicas; durable dedup (a DB/ledger key) is a
    separate follow-up and is documented as such — the webhook itself is non-mutating either way.
    """

    def __init__(self, secret: str, provider: str = "creatomate", *, seen: Optional[Set[str]] = None):
        self._secret = secret or ""
        self._provider = provider
        self._seen: Set[str] = seen if seen is not None else set()

    def verify_and_parse(self, headers: Mapping[str, str], body: bytes) -> RenderEvent:
        provided = extract_signature(headers)
        if not verify_signature(self._secret, body, provided):
            raise WebhookSignatureError("webhook signature verification failed — event rejected")
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except (ValueError, UnicodeDecodeError) as e:
            raise ValidationError(f"webhook body is not valid JSON: {e}") from None
        if not isinstance(payload, dict):
            raise ValidationError("webhook body must be a JSON object")
        job_id = str(payload.get("job_id") or payload.get("id") or "")
        status = str(payload.get("status") or "")
        if not job_id or status not in contracts.STATES:
            raise ValidationError(f"webhook missing/invalid job_id/status (status={status!r})")
        artifact_url = payload.get("url") or payload.get("artifact_url")
        return RenderEvent(job_id=job_id, status=status, provider=self._provider,
                           artifact_url=str(artifact_url) if artifact_url else None, raw=payload)

    def is_duplicate(self, event: RenderEvent) -> bool:
        key = f"{event.provider}:{event.job_id}:{event.status}"
        if key in self._seen:
            return True
        self._seen.add(key)
        return False
