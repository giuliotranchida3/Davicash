from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.analysis.service import get_chart, get_events, get_snapshots, get_zones
from davicash.analysis.sessions import build_sessions
from davicash.api.security import require_auth
from davicash.core.config import get_settings
from davicash.core.db import get_session
from davicash.data.cot_service import cot_payload
from davicash.data.types import TIMEFRAMES
from davicash.models import Candle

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


@router.get("/sessions")
async def sessions(
    t_from: datetime | None = None,
    t_to: datetime | None = None,
    at: datetime | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Sessioni (Tokyo, Londra, New York), Killzone, overlap, aperture e statistiche dalle candele REALI.

    `at`: istante di riferimento per gli stati attivo/chiuso (predefinito: adesso)."""
    now = (at or datetime.now(UTC)).astimezone(UTC)
    b = (t_to or now + timedelta(hours=24)).astimezone(UTC)
    a = (t_from or b - timedelta(hours=96)).astimezone(UTC)
    if b <= a or b - a > timedelta(days=30):
        raise HTTPException(400, "intervallo non valido (massimo 30 giorni)")
    res_min = 5 if b - a <= timedelta(days=5) else 15
    tf = "M5" if res_min == 5 else "M15"
    rows = (
        await session.execute(
            select(Candle)
            .where(
                Candle.symbol == get_settings().symbol,
                Candle.timeframe == tf,
                Candle.ts_open >= a - timedelta(hours=6),
                Candle.ts_open < b,
            )
            .order_by(Candle.ts_open)
        )
    ).scalars()
    bars = [(c.ts_open, float(c.open), float(c.high), float(c.low), float(c.close)) for c in rows]
    out = build_sessions(bars, now, a, b, res_min)
    out["source"] = f"candele {tf} salvate (provider: {get_settings().data_provider})"
    out["candles_used"] = len(bars)
    return out


CATEGORY_IT = {
    "managed_money": "Managed Money (fondi)",
    "swap_dealers": "Swap Dealers (banche/dealer)",
    "producer_merchant": "Produttori/commercianti (Producer/Merchant)",
    "other_reportables": "Altri operatori segnalati",
    "non_reportable": "Non segnalati (piccoli operatori)",
}


@router.get("/institutional")
async def institutional(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Flussi istituzionali: SOLO dati verificabili (COT settimanale CFTC). Nessuna operazione inventata."""
    cot = await cot_payload(session, 12)
    not_available = [
        "Ordini o operazioni di singole banche e investitori istituzionali: nessuna fonte pubblica li fornisce",
        "Flussi intraday e transazioni con prezzo/quantità/lato (footprint, tape): richiedono feed a pagamento",
        "Volume COMEX intraday: il volume del provider è volume tick spot/CFD, non volume COMEX",
    ]
    if not cot.get("available"):
        return {
            "available": False,
            "items": [],
            "reason": cot.get("reason", "report COT non ancora caricato"),
            "not_available": not_available,
        }
    items = []
    for key, c in cot["categories"].items():
        net = c["net"]
        items.append(
            {
                "operator": CATEGORY_IT.get(key, key),
                "market": "COMEX Gold (futures)",
                "reported_for": cot["report_date"],
                "position": "NET LONG" if net > 0 else "NET SHORT" if net < 0 else "NEUTRO",
                "net_contracts": net,
                "long": c["long"],
                "short": c["short"],
                "change_net_week": c["change_net"],
                "percentile_52w": c["percentile_52w"],
                "kind": "observed",
            }
        )
    return {
        "available": True,
        "source": cot["source"],
        "published_lag": cot["published_lag"],
        "report_date": cot["report_date"],
        "items": items,
        "note": (
            "Sono posizioni nette settimanali per categoria di operatore (non ordini): dato di martedì, "
            "pubblicato venerdì. «NET LONG/SHORT» descrive la posizione, non un'operazione BUY/SELL."
        ),
        "not_available": not_available,
    }
