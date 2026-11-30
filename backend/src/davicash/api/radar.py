"""API del RADAR: tutti i moduli, escursioni MAE/MFE filtrabili, snapshot recuperabili, Walk-Forward Gate."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.api.security import require_auth
from davicash.core import appconfig
from davicash.core.config import get_settings
from davicash.core.db import get_session, get_sessionmaker
from davicash.models import RadarSnapshot
from davicash.radar.page import build_radar, excursion_records, latest_walkforward
from davicash.radar.service import verify
from davicash.radar.trading import excursion_stats
from davicash.trading.backtest_job import BACKTEST_TFS, BacktestDataError, create_run, run_wf_job

router = APIRouter(prefix="/radar", dependencies=[Depends(require_auth)])
_bg: set[asyncio.Task[None]] = set()


@router.get("")
async def radar(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await build_radar(session)


@router.get("/excursions")
async def excursions(
    session_name: str | None = Query(None, alias="session"),
    weekday: str | None = None,
    strategy: str | None = None,
    direction: str | None = None,
    tf: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """MAE/MFE delle operazioni PAPER chiuse, filtrabili. Solo dati salvati dalle operazioni: nulla di inventato."""
    recs = await excursion_records(session)
    return excursion_stats(
        recs, session=session_name, weekday=weekday, strategy=strategy, direction=direction, tf=tf
    )


@router.get("/snapshots")
async def snapshots(
    limit: int = Query(30, ge=1, le=200), session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    rows = (
        (
            await session.execute(
                select(RadarSnapshot)
                .order_by(RadarSnapshot.ts.desc(), RadarSnapshot.created_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    out = []
    for r in rows:
        raw = r.payload.get("decision")
        decision: dict[str, Any] = {k: v for k, v in raw.items()} if isinstance(raw, dict) else {}
        out.append(
            {
                "id": r.id,
                "ts": r.ts.isoformat(),
                "kind": r.kind,
                "signal_id": r.signal_id,
                "intact": verify(r),
                "direction": decision.get("direction"),
            }
        )
    return {"snapshots": out}


@router.get("/snapshots/{sid}")
async def snapshot(sid: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    r = await session.get(RadarSnapshot, sid)
    if r is None:
        raise HTTPException(404, "snapshot non trovato")
    return {
        "id": r.id,
        "ts": r.ts.isoformat(),
        "kind": r.kind,
        "signal_id": r.signal_id,
        "intact": verify(r),
        "payload": r.payload,
    }


class WalkForwardReq(BaseModel):
    tf: str = "M15"
    days: int = Field(180, ge=30, le=730)
    folds: int = Field(4, ge=2, le=12)
    oos_fraction: float = Field(0.3, gt=0.1, lt=0.6)


@router.post("/walkforward")
async def start_walkforward(
    body: WalkForwardReq, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    if body.tf not in BACKTEST_TFS:
        raise HTTPException(
            400, f"timeframe non supportato: {body.tf} (usa {', '.join(BACKTEST_TFS)})"
        )
    end = datetime.now(UTC).replace(second=0, microsecond=0)
    start = end - timedelta(days=body.days)
    try:
        strat, risk, inst = (
            await appconfig.load(session, "strategy"),
            await appconfig.load(session, "risk"),
            await appconfig.load(session, "instrument"),
        )
        sim, news_p = await appconfig.load(session, "sim"), await appconfig.load(session, "news")
        rid = await create_run(session, body.tf, start, end, f"WF {body.folds} finestre {body.tf}")
        await session.commit()
    except BacktestDataError as exc:
        raise HTTPException(409 if "già in esecuzione" in str(exc) else 400, str(exc)) from exc
    task = asyncio.create_task(
        run_wf_job(
            get_sessionmaker(),
            get_settings().symbol,
            rid,
            body.tf,
            start,
            end,
            body.folds,
            body.oos_fraction,
            strat,
            risk,
            inst,
            sim,
            news_p,
        )
    )
    _bg.add(task)
    task.add_done_callback(_bg.discard)
    return {
        "id": rid,
        "status": "running",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "folds": body.folds,
    }


@router.get("/walkforward")
async def walkforward(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await latest_walkforward(session)
