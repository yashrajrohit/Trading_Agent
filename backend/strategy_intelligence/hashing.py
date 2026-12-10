"""
Canonical Deterministic Hashing & Seeding Utilities for PS-11.
"""

import hashlib
import json
from typing import Any
from pydantic import BaseModel


def canonical_hash(obj: Any, length: int = 16) -> str:
    """Compute stable SHA-256 hex digest over normalized JSON serialization."""
    if isinstance(obj, BaseModel):
        payload = obj.model_dump(mode="json")
    else:
        payload = obj
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:length]

