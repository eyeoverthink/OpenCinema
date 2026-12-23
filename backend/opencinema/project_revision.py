"""Stable identity of a project JSON snapshot, not its external asset bytes."""
import hashlib
import json
from typing import Any


def project_sha256(project: dict[str, Any]) -> str:
    encoded = json.dumps(project, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
