"""
Signatures for analysis payloads.

The browser sends an analysis back to request its PDF. Signing it lets the server refuse
edited payloads, so nobody can produce a RetractGuard report with an invented score.
"""

import hashlib
import hmac
import json
import os
import secrets
from typing import Any, Dict

SIGNATURE_FIELD = "signature"
_SECRET = (os.environ.get("RETRACTGUARD_SECRET_KEY") or secrets.token_hex(32)).encode()


def _canonical(value: Any) -> Any:
    """JavaScript serialises 14.0 as 14, so whole-number floats are compared as integers."""
    if isinstance(value, dict):
        return {k: _canonical(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _digest(payload: Dict[str, Any]) -> str:
    body = {k: v for k, v in payload.items() if k != SIGNATURE_FIELD}
    text = json.dumps(_canonical(body), sort_keys=True, separators=(",", ":"))
    return hmac.new(_SECRET, text.encode(), hashlib.sha256).hexdigest()


def sign(payload: Dict[str, Any]) -> Dict[str, Any]:
    return {**payload, SIGNATURE_FIELD: _digest(payload)}


def is_authentic(payload: Dict[str, Any]) -> bool:
    return hmac.compare_digest(str(payload.get(SIGNATURE_FIELD) or ""), _digest(payload))
