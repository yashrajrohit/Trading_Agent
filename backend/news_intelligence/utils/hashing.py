"""
Deterministic hashing utilities for PS-08 canonical article/event IDs and dataset manifests.
"""

import hashlib
import json
from typing import Any


def canonical_hash(payload: Any, length: int = 16) -> str:
    serialized = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:length]


def text_sha256(text: str, length: int = 32) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:length]

