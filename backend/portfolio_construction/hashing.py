"""
Deterministic Canonical Hashing Utilities for PS-09 Reproducibility.
"""

import hashlib
import json
from typing import Any


def canonical_hash(payload: Any, length: int = 16) -> str:
    """Compute stable SHA-256 hex digest for nested dicts/lists/models."""
    if hasattr(payload, "model_dump"):
        obj = payload.model_dump(mode="json")
    else:
        obj = payload
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:length]

