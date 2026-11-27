"""Snapshot deterministico: stessi input -> stesso identificativo. Serve a registrare e ritrovare ogni decisione."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical(payload: Any) -> str:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False
    )


def snapshot_id(payload: Any) -> str:
    return hashlib.sha1(canonical(payload).encode()).hexdigest()
