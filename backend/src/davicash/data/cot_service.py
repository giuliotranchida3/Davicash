"""Refresh e lettura del COT. Idempotente: upsert per (market_code, report_date)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, cast

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.data.cot import GOLD_CODE, CftcProvider, CotRow, derive, net
from davicash.data.types import ProviderError
from davicash.models import CotReport

log = structlog.get_logger()

NOTES = [
    "Dato OSSERVATO: report CFTC 'Disaggregated Futures Only', oro COMEX (futures GC).",
    "NON riguarda il mercato spot/CFD XAU/USD e non è volume tick.",
    "Fotografia di martedì, pubblicata il venerdì: ritardo di almeno 3 giorni.",
    "Le categorie sono aggregati CFTC di operatori, non banche o fondi singoli.",
    "Percentili ed 'estremi' sono INTERPRETAZIONI statistiche calcolate da DAVICASH.",
]


async def save_rows(session: AsyncSession, rows: list[CotRow]) -> int:
    if not rows:
        return 0
    stmt = insert(CotReport).values(
        [
            {
                "market_code": r.market_code,
                "report_date": r.report_date,
                "open_interest": r.open_interest,
                "change_open_interest": r.change_open_interest,
                "categories": r.categories,
                "totals": r.totals,
            }
            for r in rows
        ]
    )
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["market_code", "report_date"],
            set_={
                k: stmt.excluded[k]
                for k in ("open_interest", "change_open_interest", "categories", "totals")
            },
        )
    )
    return len(rows)


async def load_rows(
    session: AsyncSession, weeks: int = 104, market: str = GOLD_CODE
) -> list[CotRow]:
    q = (
        select(CotReport)
        .where(CotReport.market_code == market)
        .order_by(CotReport.report_date.desc())
        .limit(weeks)
    )
    return [
        CotRow(
            r.report_date,
            r.market_code,
            r.open_interest,
            r.change_open_interest,
            cast(dict[str, dict[str, int | None]], r.categories),
            cast(dict[str, int], r.totals),
        )
        for r in reversed((await session.execute(q)).scalars().all())
    ]


def expected_latest(today: date) -> date:
    """Il report con data martedì T esce il venerdì T+3 (~15:30 ET): ultima data attesa a `today`."""
    d = today
    while d.weekday() != 4:  # ultimo venerdì (incluso oggi)
        d -= timedelta(days=1)
    return d - timedelta(days=3)


async def refresh_if_needed(
    sm: async_sessionmaker[AsyncSession], provider: CftcProvider, now: datetime, weeks: int = 60
) -> int:
    async with sm() as s:
        rows = await load_rows(s, 1)
    if rows and rows[-1].report_date >= expected_latest(now.date()):
        return 0
    try:
        fetched = await provider.fetch(weeks)
    except ProviderError as exc:
        log.warning("cot_fetch_failed", error=str(exc))
        return 0
    async with sm() as s:
        n = await save_rows(s, fetched)
        await s.commit()
    log.info("cot_saved", rows=n)
    return n


async def cot_payload(session: AsyncSession, weeks: int = 52) -> dict[str, Any]:
    rows = await load_rows(session, max(weeks, 52))
    if not rows:
        return {"available": False, "notes": NOTES, "reason": "report COT non ancora scaricato"}
    d = derive(rows, 52)
    hist = [
        {
            "date": r.report_date.isoformat(),
            "open_interest": r.open_interest,
            **{k: net(v) for k, v in r.categories.items()},
        }
        for r in rows[-weeks:]
    ]
    return {
        "available": True,
        "source": "CFTC Disaggregated Futures Only · GOLD - COMMODITY EXCHANGE INC. (088691)",
        "kind": "observed",
        "published_lag": "dato di martedì, pubblicato venerdì",
        "notes": NOTES,
        **d,
        "history_net": hist,
    }
