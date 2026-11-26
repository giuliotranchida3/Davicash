from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.analysis.service import get_chart, get_events, get_snapshots, get_zones
from davicash.api.security import require_auth
from davicash.core.config import get_settings
from davicash.core.db import get_session
from davicash.data.types import TIMEFRAMES

router = APIRouter(prefix="/analysis", dependencies=[Depends(require_auth)])


@router.get("/snapshot")
async def snapshot(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return {
        "symbol": get_settings().symbol,
        "timeframes": await get_snapshots(session, get_settings().symbol),
    }


@router.get("/events")
async def events(
    timeframe: str | None = None,
    category: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if timeframe is not None and timeframe not in TIMEFRAMES:
        raise HTTPException(400, f"timeframe non valido: {timeframe}")
    if category is not None and category not in ("ema", "pattern", "structure", "smc", "flow"):
        raise HTTPException(400, f"categoria non valida: {category}")
    return {"events": await get_events(session, get_settings().symbol, timeframe, category, limit)}


@router.get("/smc/zones")
async def smc_zones(
    timeframe: str | None = None,
    kind: str | None = None,
    state: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if timeframe is not None and timeframe not in TIMEFRAMES:
        raise HTTPException(400, f"timeframe non valido: {timeframe}")
    if kind is not None and kind not in ("fvg", "ob", "eqh", "eql"):
        raise HTTPException(400, f"tipo non valido: {kind}")
    return {"zones": await get_zones(session, get_settings().symbol, timeframe, kind, state, limit)}


@router.get("/smc/chart")
async def smc_chart(
    timeframe: str = "M15",
    limit: int = Query(150, ge=20, le=600),
    until: datetime | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if timeframe not in TIMEFRAMES:
        raise HTTPException(400, f"timeframe non valido: {timeframe}")
    return await get_chart(session, get_settings().symbol, timeframe, limit, until)
