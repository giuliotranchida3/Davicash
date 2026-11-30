from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.api.security import require_auth
from davicash.core.config import get_settings
from davicash.core.db import get_session
from davicash.data import repository as repo
from davicash.data.pubsub import CHANNEL
from davicash.data.types import TIMEFRAMES

log = structlog.get_logger()


def token_ok(token: str | None) -> bool:
    """Per il WebSocket: se l'autenticazione è attiva serve un token valido (JWT o token statico)."""
    from davicash.api.security import auth_active, verify_token

    return (not auth_active()) or verify_token(token)


router = APIRouter(prefix="/market", dependencies=[Depends(require_auth)])


async def feed_snapshot(session: AsyncSession) -> dict[str, Any]:
    """Ultimo stato del feed. Se l'engine non aggiorna da troppo tempo, lo dichiara."""
    hb = await repo.get_heartbeat(session, "feed")
    if hb is None:
        return {"available": False, "reason": "il feed non ha ancora prodotto dati"}
    detail = dict(hb.detail)
    stale_after = max(3 * float(str(detail.get("poll_interval_s", 120))), 60)
    engine_alive = datetime.now(UTC) - hb.updated_at < timedelta(seconds=stale_after)
    return {
        "available": True,
        "engine_alive": engine_alive,
        "updated_at": hb.updated_at.isoformat(),
        **detail,
    }


@router.get("/price")
async def price(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await feed_snapshot(session)


@router.get("/spread")
async def spread(
    minutes: int = Query(120, ge=5, le=1440),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Spread osservato: stato attuale (dal feed) e storico al minuto (solo quotazioni bid/ask reali)."""
    snap = await feed_snapshot(session)
    s = get_settings()
    since = datetime.now(UTC) - timedelta(minutes=minutes)
    rows = await repo.get_spread_minutes(session, s.symbol, since)
    return {
        "snapshot": snap.get("spread"),
        "feed_available": snap.get("available", False),
        "history": [
            {
                "t": r.minute.isoformat(),
                "avg": float(r.avg),
                "min": float(r.min),
                "max": float(r.max),
                "n": r.n,
            }
            for r in rows
        ],
        "source": rows[-1].source if rows else (snap.get("spread") or {}).get("source"),
    }


@router.get("/candles")
async def candles(
    timeframe: str = "M1",
    limit: int = Query(200, ge=1, le=5000),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if timeframe not in TIMEFRAMES:
        raise HTTPException(400, f"timeframe non valido: {timeframe}")
    s = get_settings()
    rows = await repo.get_candles(session, s.symbol, timeframe, limit)
    return {
        "symbol": s.symbol,
        "timeframe": timeframe,
        "candles": [
            {
                "t": c.ts_open.isoformat(),
                "o": str(c.open),
                "h": str(c.high),
                "l": str(c.low),
                "c": str(c.close),
                "v": c.volume,
                "complete": c.complete,
                "source": c.source,
            }
            for c in rows
        ],
    }


class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def broadcast(self, message: str) -> None:
        for ws in list(self.clients):
            try:
                await ws.send_text(message)
            except Exception:  # noqa: BLE001 - client caduto
                self.clients.discard(ws)


hub = Hub()


async def listen_forever() -> None:
    """Ascolta gli eventi dell'engine (Postgres NOTIFY) e li inoltra ai client WebSocket."""
    dsn = get_settings().asyncpg_dsn
    while True:
        conn = None
        try:
            conn = await asyncpg.connect(dsn)

            def on_event(_c: Any, _pid: int, _ch: str, payload: str) -> None:
                asyncio.get_running_loop().create_task(hub.broadcast(payload))

            await conn.add_listener(CHANNEL, on_event)
            while not conn.is_closed():
                await asyncio.sleep(5)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("listen_error", error=str(exc)[:200])
        finally:
            if conn is not None:
                with contextlib.suppress(Exception):
                    await conn.close()
        await asyncio.sleep(3)


ws_router = APIRouter()


@ws_router.websocket("/ws")
async def ws_endpoint(ws: WebSocket, token: str | None = None) -> None:
    if not token_ok(token):
        await ws.close(code=4401)
        return
    await ws.accept()
    import json

    from davicash.core.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        await ws.send_text(json.dumps({"type": "snapshot", **await feed_snapshot(session)}))
    hub.clients.add(ws)
    try:
        while True:
            await ws.receive_text()  # tiene viva la connessione; il client non invia comandi
    except Exception:  # noqa: BLE001 - disconnessione del client
        log.debug("ws_closed")
    finally:
        hub.clients.discard(ws)
