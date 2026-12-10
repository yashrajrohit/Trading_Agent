"""
Deterministic Canonical Hashing Utilities for PS-10 Reproducibility.
"""

import hashlib
import json
from typing import Any


def canonical_hash(payload: Any, length: int = 16) -> str:
    if hasattr(payload, "model_dump"):
        obj = payload.model_dump(mode="json")
    else:
        obj = payload
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:length]

