from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.analysis.flow.availability import availability
from davicash.analysis.flow.metrics import cvd, volume_available
from davicash.analysis.flow.profile import volume_profile
from davicash.analysis.flow.types import FBar
from davicash.api.security import require_auth
from davicash.core.config import get_settings
from davicash.core.db import get_session
from davicash.data import repository as repo
from davicash.data.cot_service import cot_payload, load_rows
from davicash.data.types import TIMEFRAMES
from davicash.models import AnalysisSnapshot, Candle

router = APIRouter(prefix="/flow", dependencies=[Depends(require_auth)])


def _fbars(rows: list[Candle]) -> list[FBar]:
    return [
        FBar(
            c.ts_open,
            float(c.open),
            float(c.high),
            float(c.low),
            float(c.close),
            float(c.volume or 0),
        )
        for c in rows
    ]


@router.get("/overview")
async def overview(
    timeframe: str = "M15",
    bars: int = Query(150, ge=30, le=600),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if timeframe not in TIMEFRAMES:
        raise HTTPException(400, f"timeframe non valido: {timeframe}")
    s = get_settings()
    rows = await repo.get_candles(session, s.symbol, timeframe, bars)
    fb = _fbars(rows)
    has_vol = volume_available(fb)
    source = rows[-1].source.removeprefix("agg:") if rows else s.data_provider
    cot_loaded = bool(await load_rows(session, 1))
    snap = (
        await session.execute(
            select(AnalysisSnapshot).where(
                AnalysisSnapshot.symbol == s.symbol, AnalysisSnapshot.timeframe == timeframe
            )
        )
    ).scalar_one_or_none()
    series = cvd(fb)
    return {
        "symbol": s.symbol,
        "timeframe": timeframe,
        "source": source,
        "has_volume": has_vol,
        "volume_kind": "tick_volume" if has_vol else "none",
        "disclaimer": "Volume tick spot/CFD: non è il volume centralizzato dei futures COMEX. "
        "Buy/sell % e CVD sono stime; accumulazione/distribuzione sono interpretazioni.",
        "availability": availability(has_vol, s.data_provider == "oanda", cot_loaded, source),
        "flow": (snap.data.get("flow") if snap else None),
        "cvd": [{"t": b.ts.isoformat(), "v": v} for b, v in zip(fb, series, strict=True)]
        if has_vol
        else [],
    }


@router.get("/profile")
async def profile(
    hours: int = Query(24, ge=1, le=240),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    s = get_settings()
    end = datetime.now(UTC)
    full = await session.execute(
        select(Candle)
        .where(
            Candle.symbol == s.symbol,
            Candle.timeframe == "M1",
            Candle.ts_open >= end - timedelta(hours=hours),
        )
        .order_by(Candle.ts_open)
    )
    fb = _fbars(list(full.scalars()))
    prof = volume_profile(fb)
    if prof is None:
        return {"available": False, "reason": "dati insufficienti per il profilo", "hours": hours}
    return {"available": True, "hours": hours, **prof}


@router.get("/cot")
async def cot(
    weeks: int = Query(52, ge=4, le=104),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await cot_payload(session, weeks)
