"""Recupero, salvataggio e consultazione del calendario economico."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.analysis.flow.types import FBar
from davicash.data.types import ProviderError
from davicash.models import Candle, NewsEventRow
from davicash.news.engine import NewsEvent, make_id, parse_faireconomy, reaction

log = structlog.get_logger()
FF_URL = "https://nfs.faireconomy.media"
FF_PATH = "/ff_calendar_thisweek.json"


class FaireEconomyProvider:
    """Calendario settimanale ForexFactory (feed JSON pubblico, non ufficiale). Nessun valore 'effettivo'."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient(base_url=FF_URL, timeout=30)

    async def fetch(self) -> list[NewsEvent]:
        try:
            r = await self._client.get(FF_PATH)
        except httpx.HTTPError as exc:
            raise ProviderError(f"rete: {type(exc).__name__}") from exc
        if r.status_code != 200:
            raise ProviderError(f"calendario HTTP {r.status_code}")
        try:
            data = r.json()
        except ValueError as exc:
            raise ProviderError("calendario: risposta non JSON") from exc
        return parse_faireconomy(data)

    async def aclose(self) -> None:
        await self._client.aclose()


def to_event(r: NewsEventRow) -> NewsEvent:
    return NewsEvent(
        r.title,
        r.currency,
        r.impact,
        r.ts,
        r.source,
        r.forecast,
        r.previous,
        r.actual,
        r.status,
        r.category,
        r.key_event,
        r.tz_original,
        r.url,
        r.id,
    )


async def save_events(session: AsyncSession, events: list[NewsEvent]) -> int:
    if not events:
        return 0
    rows = [
        {
            "id": e.id,
            "source": e.source,
            "title": e.title,
            "currency": e.currency,
            "impact": e.impact,
            "ts": e.ts,
            "forecast": e.forecast,
            "previous": e.previous,
            "actual": e.actual,
            "status": e.status,
            "category": e.category,
            "key_event": e.key_event,
            "tz_original": e.tz_original,
            "url": e.url,
        }
        for e in events
    ]
    stmt = insert(NewsEventRow).values(rows)
    # aggiorna solo i campi che la fonte può correggere; non tocca la reazione già calcolata
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["id"],
            set_={
                "forecast": stmt.excluded.forecast,
                "previous": stmt.excluded.previous,
                "impact": stmt.excluded.impact,
                "actual": stmt.excluded.actual,
            },
        )
    )
    return len(rows)


async def refresh(sm: async_sessionmaker[AsyncSession], provider: FaireEconomyProvider) -> int:
    try:
        events = await provider.fetch()
    except ProviderError as exc:
        log.warning("news_fetch_failed", error=str(exc))
        return 0
    async with sm() as s:
        n = await save_events(s, events)
        await s.commit()
    return n


async def add_manual(
    session: AsyncSession,
    title: str,
    ts: datetime,
    impact: str,
    status: str,
    category: str = "geopolitical",
    currency: str = "USD",
    source: str = "manuale",
    url: str | None = None,
) -> NewsEvent:
    if status not in ("confirmed", "unconfirmed"):
        raise ValueError("status deve essere 'confirmed' o 'unconfirmed'")
    if impact not in ("low", "medium", "high"):
        raise ValueError("impact non valido")
    if ts.tzinfo is None:
        raise ValueError("l'orario deve includere il fuso orario")
    e = NewsEvent(
        title.strip()[:200],
        currency.upper(),
        impact,
        ts.astimezone(UTC),
        source[:40],
        None,
        None,
        None,
        status,
        category,
        False,
        None,
        url,
        make_id("manual", title, ts),
    )
    await save_events(session, [e])
    return e


async def load_events(session: AsyncSession, start: datetime, end: datetime) -> list[NewsEvent]:
    q = (
        select(NewsEventRow)
        .where(NewsEventRow.ts >= start, NewsEventRow.ts <= end)
        .order_by(NewsEventRow.ts)
    )
    return [to_event(r) for r in (await session.execute(q)).scalars()]


async def compute_reactions(
    sm: async_sessionmaker[AsyncSession], symbol: str, now: datetime
) -> int:
    """Reazione OSSERVATA per gli eventi USD ad alto impatto di oltre 60 minuti fa (usa le M1 reali salvate)."""
    done = 0
    async with sm() as s:
        rows = (
            (
                await s.execute(
                    select(NewsEventRow).where(
                        NewsEventRow.ts < now - timedelta(minutes=61),
                        NewsEventRow.ts > now - timedelta(days=3),
                        NewsEventRow.impact == "high",
                        NewsEventRow.reaction.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        for r in rows:
            cs = (
                (
                    await s.execute(
                        select(Candle)
                        .where(
                            Candle.symbol == symbol,
                            Candle.timeframe == "M1",
                            Candle.ts_open >= r.ts - timedelta(minutes=30),
                            Candle.ts_open < r.ts + timedelta(minutes=61),
                        )
                        .order_by(Candle.ts_open)
                    )
                )
                .scalars()
                .all()
            )
            bars = [
                FBar(c.ts_open, float(c.open), float(c.high), float(c.low), float(c.close))
                for c in cs
            ]
            res: dict[str, Any] | None = reaction(bars, r.ts, None)
            if res is not None and res.get("60m") is not None:
                r.reaction = res
                done += 1
        await s.commit()
    return done
