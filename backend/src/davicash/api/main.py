import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fastapi import Depends, FastAPI, Response
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from davicash import __version__
from davicash.api.analysis import router as analysis_router
from davicash.api.flow import router as flow_router
from davicash.api.learning import router as learning_router
from davicash.api.market import listen_forever, ws_router
from davicash.api.market import router as market_router
from davicash.api.radar import router as radar_router
from davicash.api.security import router as security_router
from davicash.api.system import router as system_router
from davicash.api.trading import router as trading_router
from davicash.core.config import get_settings
from davicash.core.db import dispose_engine, get_session
from davicash.core.logging import configure_logging
from davicash.models import SystemHeartbeat


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    configure_logging(s.log_level, json=s.environment == "production")
    listener = asyncio.create_task(listen_forever())
    yield
    listener.cancel()
    await dispose_engine()


app = FastAPI(title="DAVICASH", version=__version__, lifespan=lifespan)
app.include_router(security_router)
app.include_router(market_router)
app.include_router(analysis_router)
app.include_router(flow_router)
app.include_router(trading_router)
app.include_router(radar_router)
app.include_router(learning_router)
app.include_router(system_router)
app.include_router(ws_router)


@app.get("/health")
async def health(
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    """Stato del sistema. 503 se il DB non risponde; l'engine è 'ok' solo con heartbeat recente."""
    s = get_settings()
    out: dict[str, object] = {
        "version": __version__,
        "execution_mode": s.execution_mode,
        "database": "down",
        "engine": "unknown",
    }
    try:
        await session.execute(text("SELECT 1"))
        out["database"] = "ok"
        hb = (
            await session.execute(
                select(SystemHeartbeat).where(SystemHeartbeat.component == "engine")
            )
        ).scalar_one_or_none()
        if hb is None:
            out["engine"] = "no_heartbeat"
        else:
            fresh = datetime.now(UTC) - hb.updated_at < timedelta(
                seconds=3 * s.heartbeat_interval_s
            )
            out["engine"] = "ok" if fresh else "stale"
    except Exception:  # noqa: BLE001 - qualunque errore DB => 503
        response.status_code = 503
    return out
