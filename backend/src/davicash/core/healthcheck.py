"""Health check per Docker: python -m davicash.core.healthcheck engine|api. Exit 0 = sano, 1 = non sano."""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from typing import Any

import psycopg2  # type: ignore[import-untyped]

from davicash.core.config import get_settings


def evaluate(
    component: str, heartbeats: dict[str, datetime], now: datetime, interval_s: float
) -> tuple[bool, str]:
    """Funzione pura: il componente è sano se il suo heartbeat è recente (< 3 intervalli)."""
    hb = heartbeats.get(component)
    if hb is None:
        return False, f"nessun heartbeat per '{component}'"
    age = (now - hb).total_seconds()
    if age > 3 * interval_s:
        return False, f"heartbeat di '{component}' fermo da {age:.0f}s"
    return True, f"{component} ok ({age:.0f}s)"


def run(component: str) -> int:
    s = get_settings()
    try:
        conn: Any = psycopg2.connect(
            s.sync_database_url.replace("postgresql+psycopg2", "postgresql"), connect_timeout=5
        )
    except Exception as exc:  # noqa: BLE001
        print(f"database non raggiungibile: {type(exc).__name__}")
        return 1
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT component, updated_at FROM system_heartbeat")
            hb = {c: t for c, t in cur.fetchall()}
    finally:
        conn.close()
    ok, msg = evaluate(component, hb, datetime.now(UTC), float(s.heartbeat_interval_s))
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else "engine"))
