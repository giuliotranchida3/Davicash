"""Radar: letture dal database (slippage delle operazioni PAPER, ecc.). Il calcolo vero sta nei moduli puri."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.analysis.sessions import session_label
from davicash.models import RadarSnapshot, Signal
from davicash.radar.slippage import slippage_stats
from davicash.radar.snapshot import canonical, snapshot_id


async def slippage_records(s: AsyncSession, limit: int = 200) -> list[dict[str, Any]]:
    """Slippage delle operazioni PAPER eseguite: ingresso e uscite a stop. SIMULATO (modello), non reale."""
    rows = (
        (
            await s.execute(
                select(Signal)
                .where(Signal.filled.is_(True))
                .order_by(Signal.id.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    out: list[dict[str, Any]] = []
    for x in reversed(rows):
        plan: dict[str, Any] = dict(x.plan)
        res: dict[str, Any] = dict(x.result or {})
        events: list[dict[str, Any]] = list(res.get("events", []))
        entry = next(
            (e for e in events if e["type"] == "entry" and e.get("price") is not None), None
        )
        if entry is not None and x.opened_ts is not None:
            out.append(
                {
                    "signal_id": x.id,
                    "ts": x.opened_ts.isoformat(),
                    "session": session_label(x.opened_ts),
                    "direction": x.direction,
                    "kind": "entry",
                    "requested": float(plan["entry"]),
                    "executed": float(entry["price"]),
                    "source": "simulated",
                }
            )
            for e in events:
                if e["type"] in ("sl", "be") and e.get("price") is not None:
                    requested = float(plan["sl"]) if e["type"] == "sl" else float(entry["price"])
                    out.append(
                        {
                            "signal_id": x.id,
                            "ts": e["ts"],
                            "session": session_label(datetime.fromisoformat(e["ts"])),
                            "direction": x.direction,
                            "kind": "stop",
                            "requested": requested,
                            "executed": float(e["price"]),
                            "source": "simulated",
                        }
                    )
    return out


async def load_slippage(s: AsyncSession) -> dict[str, Any]:
    return slippage_stats(await slippage_records(s))


def snapshot_payload(
    kind: str,
    tf: str,
    strategy_version: str,
    decision: dict[str, Any],
    view: dict[str, Any],
    params: dict[str, Any],
) -> dict[str, Any]:
    """Contenuto DETERMINISTICO di uno snapshot: niente orologio di sistema, solo input e esito della decisione."""
    return {
        "strategy_version": strategy_version,
        "tf": tf,
        "asof": view.get("asof"),
        "decision": {
            "kind": kind,
            "direction": decision.get("direction"),
            "score": decision.get("score"),
            "blocks": decision.get("blocks"),
            "warnings": decision.get("warnings"),
        },
        "radar": decision.get("radar"),
        "view": view,
        "params": params,
    }


async def save_snapshot(
    s: AsyncSession, ts: datetime, kind: str, payload: dict[str, Any], signal_id: int | None = None
) -> str:
    """Registra lo snapshot (idempotente: stesso contenuto = stesso id). Se c'è un segnale, lo collega."""
    sid = snapshot_id(payload)
    await s.execute(
        insert(RadarSnapshot)
        .values(id=sid, ts=ts, kind=kind, signal_id=signal_id, payload=payload)
        .on_conflict_do_nothing(index_elements=["id"])
    )
    if signal_id is not None:
        await s.execute(
            update(RadarSnapshot)
            .where(RadarSnapshot.id == sid, RadarSnapshot.signal_id.is_(None))
            .values(signal_id=signal_id)
        )
    return sid


def verify(row: RadarSnapshot) -> bool:
    """Integrità: l'id deve coincidere con lo sha1 del contenuto canonico (se non coincide, lo snapshot è stato alterato)."""
    return snapshot_id(row.payload) == row.id


__all__ = [
    "canonical",
    "load_slippage",
    "save_snapshot",
    "slippage_records",
    "snapshot_payload",
    "verify",
]
