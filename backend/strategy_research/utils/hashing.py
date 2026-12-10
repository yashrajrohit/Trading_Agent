"""
Canonical deterministic hashing, seeded RNG, and code-version helpers for PS-07.
"""

import hashlib
import json
import random
import subprocess
from typing import Any, Optional


def canonical_hash(payload: Any, length: int = 16) -> str:
    """Compute stable SHA-256 hex digest over any JSON-serializable object."""
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:length]


def deterministic_rng(seed: int) -> random.Random:
    """Return isolated seeded Random instance without touching global random state."""
    return random.Random(int(seed))


def detect_git_commit_short(cwd: Optional[str] = None) -> Optional[str]:
    """Best-effort short Git commit SHA for source code provenance; None if unavailable."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=cwd,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        sha = out.decode("utf-8", errors="ignore").strip()
        return sha or None
    except Exception:
        return None

