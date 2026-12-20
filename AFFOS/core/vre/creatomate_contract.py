"""AFFOS-VRE-001 — Verified Creatomate wire-contract MAPPING (official docs, confirmed 2026-12-10).

This module expresses ONLY the field/status/endpoint mapping taken from Creatomate's current official
API documentation (via the CTO Stage D preflight). It performs no network I/O, holds no credentials, and
does not enable anything — the operator still sets the API key in the environment and turns the flags on
before any live call. It exists so the live request builder maps our normalized fields onto the exact
documented provider payload and parses the documented response.

Official references (checked 2026-12-10):
  - POST https://api.creatomate.com/v2/renders         (create a render)
  - GET  https://api.creatomate.com/v2/renders/{id}    (get render status)
  - render object fields: id, status, url (+ errors / warnings); 202 Accepted on submit
  - statuses: planned | waiting | transcribing | rendering | succeeded | failed
  - output URL hosted ~30 days -> must be copied into AFFOS-controlled storage (see transfer.py)
"""
from __future__ import annotations

from typing import Dict

from . import contracts
from .config import EndpointSpec, OP_POLL, OP_SUBMIT

CREATOMATE_BASE_URL = "https://api.creatomate.com"

# OUR normalized request field -> Creatomate request field. `template_id` is already Creatomate's name,
# so only `variables` is renamed to the documented `modifications` object.
SUBMIT_FIELD_MAP: Dict[str, str] = {"variables": "modifications"}

# Creatomate render status -> our normalized lifecycle state (contracts.STATES).
STATUS_MAP: Dict[str, str] = {
    "planned": contracts.QUEUED,
    "waiting": contracts.QUEUED,
    "transcribing": contracts.RENDERING,
    "rendering": contracts.RENDERING,
    "succeeded": contracts.SUCCEEDED,
    "failed": contracts.FAILED,
}


def normalize_status(provider_status: object) -> str:
    """Map a Creatomate status string to our normalized state, or "" if unknown (caller treats as error)."""
    return STATUS_MAP.get(str(provider_status or "").strip().lower(), "")


def creatomate_endpoints() -> Dict[str, EndpointSpec]:
    """The verified EndpointSpec map for Creatomate. Supplied to VreConfig.endpoints by the operator/POC
    harness; the live gate still requires flags + credential + base_url before any call is made."""
    return {
        OP_SUBMIT: EndpointSpec(path="/v2/renders", method="POST", field_map=dict(SUBMIT_FIELD_MAP),
                                id_path="id", status_path="status", url_path="url"),
        OP_POLL: EndpointSpec(path="/v2/renders/{id}", method="GET",
                              id_path="id", status_path="status", url_path="url"),
    }
