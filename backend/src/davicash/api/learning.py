"""API dell'apprendimento: proposte, backtest fuori campione, approvazione esplicita."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.api.security import require_auth
from davicash.core.config import get_settings
from davicash.core.db import get_session, get_sessionmaker
from davicash.models import BacktestRun, StrategyVersion
from davicash.trading import learning_service as ls
from davicash.trading.backtest_job import BACKTEST_TFS, BacktestDataError, resolve_period

router = APIRouter(prefix="/learning", dependencies=[Depends(require_auth)])
_bg: set[asyncio.Task[None]] = set()


class AnalyzeReq(BaseModel):
    backtest_id: int


class ProposalBacktestReq(BaseModel):
    period: str = "90d"
    tf: str = "M15"
    start: datetime | None = None
    end: datetime | None = None
    oos_fraction: float = Field(0.3, ge=0.2, le=0.5)


class ApproveReq(BaseModel):
    confirm: bool = False
    force: bool = False


def _view(p: StrategyVersion) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "status": p.status,
        "weights": p.params.get("weights"),
        "rationale": p.rationale,
        "results": p.results,
        "created_at": p.created_at.isoformat(),
        "approved_at": p.approved_at.isoformat() if p.approved_at else None,
        "approved_by": p.approved_by,
    }


@router.post("/analyze")
async def analyze(body: AnalyzeReq, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    try:
        r = await ls.analyze_backtest(session, body.backtest_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    await session.commit()
    return r


@router.get("/proposals")
async def proposals(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (
        (
            await session.execute(
                select(StrategyVersion).order_by(StrategyVersion.id.desc()).limit(30)
            )
        )
        .scalars()
        .all()
    )
    return {
        "versions": [_view(p) for p in rows],
        "rules": "nessuna modifica diventa attiva senza: proposta → backtest fuori campione → verdetto → approvazione esplicita",
    }


@router.post("/proposals/{pid}/backtest")
async def backtest_proposal(
    pid: int, body: ProposalBacktestReq, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    p = (
        await session.execute(select(StrategyVersion).where(StrategyVersion.id == pid))
    ).scalar_one_or_none()
    if p is None or p.status not in ("proposed", "backtested"):
        raise HTTPException(409 if p else 404, "proposta non trovata o non verificabile")
    if body.tf not in BACKTEST_TFS:
        raise HTTPException(400, f"timeframe non supportato: {body.tf}")
    running = (
        await session.execute(select(BacktestRun.id).where(BacktestRun.status == "running"))
    ).first()
    busy = [
        x
        for x in (await session.execute(select(StrategyVersion))).scalars()
        if (x.results or {}).get("status") == "running"
    ]
    if running or busy:
        raise HTTPException(409, "un backtest è già in esecuzione")
    try:
        start, end = resolve_period(body.period, body.start, body.end, datetime.now(UTC))
    except BacktestDataError as exc:
        raise HTTPException(400, str(exc)) from exc
    p.results = {"status": "running"}
    await session.commit()
    task = asyncio.create_task(
        ls.run_proposal_backtest(
            get_sessionmaker(), get_settings().symbol, pid, body.tf, start, end, body.oos_fraction
        )
    )
    _bg.add(task)
    task.add_done_callback(_bg.discard)
    return {"id": pid, "status": "running"}


@router.post("/proposals/{pid}/approve")
async def approve(
    pid: int, body: ApproveReq, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    try:
        r = await ls.approve(session, pid, body.confirm, body.force)
    except ls.ApprovalError as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    return r


@router.post("/proposals/{pid}/reject")
async def reject(pid: int, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    p = (
        await session.execute(select(StrategyVersion).where(StrategyVersion.id == pid))
    ).scalar_one_or_none()
    if p is None:
        raise HTTPException(404, "proposta non trovata")
    if p.status == "active":
        raise HTTPException(409, "una versione attiva non si rifiuta")
    p.status = "rejected"
    await session.commit()
    return {"id": pid, "status": "rejected"}
