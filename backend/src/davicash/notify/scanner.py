"""Notifiche non legate a un singolo segnale: struttura, volatilità, notizie, connessione."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.core import appconfig
from davicash.models import AnalysisEvent, Setting, SystemHeartbeat
from davicash.news.engine import NewsParams, blackout, upcoming
from davicash.news.service import load_events
from davicash.notify import messages as msg
from davicash.notify.telegram import enqueue

STRUCT_TFS = ("M15", "H1", "H4", "D1")
VOL_TFS = ("M5", "M15", "H1")
VOL_RANGE_ATR = 3.0
CONN_GRACE = timedelta(minutes=3)


async def _state(s: AsyncSession, key: str) -> dict[str, Any]:
    row = (await s.execute(select(Setting).where(Setting.key == key))).scalar_one_or_none()
    return dict(row.value) if row else {}


async def _save(s: AsyncSession, key: str, value: dict[str, Any]) -> None:
    stmt = insert(Setting).values(key=key, value=value)
    await s.execute(
        stmt.on_conflict_do_update(index_elements=["key"], set_={"value": stmt.excluded.value})
    )


async def scan(sm: async_sessionmaker[AsyncSession], symbol: str, now: datetime) -> int:
    """Accoda le notifiche del periodo dall'ultimo controllo. Primo avvio: non ripesca il passato."""
    n = 0
    async with sm() as s:
        st = await _state(s, "scan_state")
        since = datetime.fromisoformat(st["last_scan"]) if st.get("last_scan") else now
        evs = (
            (
                await s.execute(
                    select(AnalysisEvent)
                    .where(
                        AnalysisEvent.symbol == symbol,
                        AnalysisEvent.category.in_(("smc", "flow")),
                        AnalysisEvent.created_at > since,
                    )
                    .order_by(AnalysisEvent.ts)
                )
            )
            .scalars()
            .all()
        )
        for e in evs:
            if (
                e.category == "smc"
                and e.timeframe in STRUCT_TFS
                and e.kind
                in ("choch_confirmed_bull", "choch_confirmed_bear", "choch_bull", "choch_bear")
            ):
                n += (
                    await enqueue(
                        s,
                        f"struct:{e.timeframe}:{e.kind}:{e.ts.isoformat()}",
                        "structure_change",
                        msg.structure_text(
                            e.timeframe, e.kind, e.direction, float(e.price), e.ts.isoformat()
                        ),
                    )
                    or 0
                )
            if (
                e.category == "flow"
                and e.kind == "range_expansion"
                and e.timeframe in VOL_TFS
                and float(str(e.details.get("range_atr", 0))) >= VOL_RANGE_ATR
            ):
                n += (
                    await enqueue(
                        s,
                        f"vol:{e.timeframe}:{e.ts.isoformat()}",
                        "volatility",
                        msg.volatility_text(
                            e.timeframe, float(str(e.details["range_atr"])), float(e.price)
                        ),
                    )
                    or 0
                )
        news_p: NewsParams = await appconfig.load(s, "news")
        events = await load_events(s, now - timedelta(hours=1), now + timedelta(hours=6))
        bo = blackout(now, events, news_p)
        for ne in upcoming(now, events, hours=news_p.upcoming_alert_min / 60, min_impact="high"):
            if ne.currency in news_p.currencies and ne.status == "confirmed" and ne.ts > now:
                mins = int((ne.ts - now).total_seconds() // 60)
                n += (
                    await enqueue(
                        s,
                        f"news:{ne.id}:soon",
                        "news",
                        msg.news_text(
                            ne.title,
                            ne.impact,
                            f"{ne.ts:%Y-%m-%d %H:%M}",
                            mins,
                            ne.source,
                            ne.status,
                            ne.forecast,
                            ne.previous,
                            news_p.enabled,
                        ),
                    )
                    or 0
                )
        del bo
        await _save(s, "scan_state", {**st, "last_scan": now.isoformat()})
        await s.commit()
    return n


async def connection_check(
    sm: async_sessionmaker[AsyncSession], now: datetime, market_open: bool
) -> str | None:
    """Macchina a stati: avvisa quando i dati diventano inaffidabili per oltre 3 minuti e quando si ripristinano."""
    async with sm() as s:
        st = await _state(s, "conn_state")
        hb = (
            await s.execute(select(SystemHeartbeat).where(SystemHeartbeat.component == "feed"))
        ).scalar_one_or_none()
        detail: dict[str, Any] = dict(hb.detail) if hb else {}
        stat: dict[str, Any] = detail.get("status", {})
        stale = hb is None or now - hb.updated_at > max(
            timedelta(seconds=3 * float(detail.get("poll_interval_s", 120))), timedelta(minutes=3)
        )
        bad = market_open and (
            stale
            or stat.get("connection") == "disconnected"
            or stat.get("freshness") in ("delayed", "no_data")
        )
        out = None
        if bad:
            since = datetime.fromisoformat(st["bad_since"]) if st.get("bad_since") else now
            if not st.get("bad_since"):
                st = {"bad_since": since.isoformat(), "notified": False}
            if not st.get("notified") and now - since >= CONN_GRACE:
                why = (
                    "feed dati assente"
                    if hb is None
                    else (
                        "engine fermo"
                        if stale
                        else f"connessione {stat.get('connection')}, dati {stat.get('freshness')}"
                    )
                )
                ep = since.isoformat()
                await enqueue(
                    s,
                    f"conn:{ep}:problem",
                    "connection",
                    msg.connection_text(
                        True,
                        f"{why} dal {since:%H:%M} UTC. Ultimo errore: {stat.get('last_error') or 'n/d'}",
                    ),
                )
                st["notified"] = True
                out = "problem"
        elif st.get("bad_since"):
            if st.get("notified"):
                await enqueue(
                    s,
                    f"conn:{st['bad_since']}:ok",
                    "connection",
                    msg.connection_text(False, "I dati di mercato sono di nuovo aggiornati."),
                )
                out = "recovered"
            st = {}
        await _save(s, "conn_state", st)
        await s.commit()
    return out
