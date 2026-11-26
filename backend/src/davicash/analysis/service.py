"""Esegue l'analisi su tutti i timeframe e salva eventi (idempotente) e snapshot."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.analysis.engine import analyze
from davicash.analysis.flow.engine import analyze_flow
from davicash.analysis.flow.params import FLOW_VERSION, FlowParams
from davicash.analysis.flow.types import FBar
from davicash.analysis.indicators import ema as _ema
from davicash.analysis.params import PARAMS_VERSION, TAParams
from davicash.analysis.smc.engine import analyze_smc
from davicash.analysis.smc.params import SMC_VERSION, SMCParams
from davicash.analysis.smc.types import Zone
from davicash.analysis.types import Bar, TAEvent
from davicash.data import repository as repo
from davicash.data.pubsub import notify
from davicash.data.types import TIMEFRAMES
from davicash.models import AnalysisEvent, AnalysisSnapshot, SMCZone

log = structlog.get_logger()


def _jsonable(d: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(json.dumps(d, default=str))
    return out


async def save_events(
    session: AsyncSession, symbol: str, events: list[TAEvent]
) -> list[dict[str, Any]]:
    """Inserisce solo gli eventi nuovi (chiave: symbol, timeframe, ts, kind). Ritorna i nuovi."""
    new: list[dict[str, Any]] = []
    for i in range(0, len(events), 500):
        rows = [
            {
                "symbol": symbol,
                "timeframe": e.timeframe,
                "ts": e.ts,
                "category": e.category,
                "kind": e.kind,
                "direction": e.direction,
                "price": round(e.price, 5),
                "details": _jsonable(e.details),
                "params_version": {"smc": SMC_VERSION, "flow": FLOW_VERSION}.get(
                    e.category, PARAMS_VERSION
                ),
            }
            for e in events[i : i + 500]
        ]
        stmt = (
            insert(AnalysisEvent)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["symbol", "timeframe", "ts", "kind"])
            .returning(
                AnalysisEvent.timeframe,
                AnalysisEvent.ts,
                AnalysisEvent.kind,
                AnalysisEvent.direction,
            )
        )
        for r in (await session.execute(stmt)).all():
            new.append({"timeframe": r[0], "ts": r[1].isoformat(), "kind": r[2], "direction": r[3]})
    return new


async def save_zones(session: AsyncSession, symbol: str, zones: list[Zone]) -> int:
    """Upsert delle zone: lo stato (open/partial/mitigated/...) viene aggiornato a ogni analisi."""
    for i in range(0, len(zones), 300):
        rows = [
            {
                "symbol": symbol,
                "timeframe": z.timeframe,
                "kind": z.kind,
                "direction": z.direction,
                "top": round(z.top, 5),
                "bottom": round(z.bottom, 5),
                "anchor_ts": z.anchor_ts,
                "formed_ts": z.formed_ts,
                "state": z.state,
                "fill_pct": None if z.fill_pct is None else round(z.fill_pct, 4),
                "retest_count": z.retest_count,
                "first_touch_ts": z.first_touch_ts,
                "closed_ts": z.closed_ts,
                "details": _jsonable(z.details),
                "params_version": SMC_VERSION,
            }
            for z in zones[i : i + 300]
        ]
        stmt = insert(SMCZone).values(rows)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["symbol", "timeframe", "kind", "direction", "anchor_ts"],
                set_={
                    k: stmt.excluded[k]
                    for k in (
                        "top",
                        "bottom",
                        "formed_ts",
                        "state",
                        "fill_pct",
                        "retest_count",
                        "first_touch_ts",
                        "closed_ts",
                        "details",
                        "params_version",
                    )
                }
                | {"updated_at": func.now()},
            )
        )
    return len(zones)


async def save_snapshot(
    session: AsyncSession,
    symbol: str,
    tf: str,
    status: str,
    data: dict[str, Any],
    last_bar_ts: datetime | None,
) -> None:
    stmt = insert(AnalysisSnapshot).values(
        symbol=symbol, timeframe=tf, last_bar_ts=last_bar_ts, status=status, data=_jsonable(data)
    )
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["symbol", "timeframe"],
            set_={
                "last_bar_ts": last_bar_ts,
                "status": status,
                "data": stmt.excluded.data,
                "updated_at": stmt.excluded.updated_at,
            },
        )
    )


class AnalysisService:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        symbol: str,
        params: TAParams | None = None,
    ) -> None:
        self.sm, self.symbol, self.params = sessionmaker, symbol, params or TAParams()
        self.smc_params = SMCParams()
        self.flow_params = FlowParams()

    async def on_ingest(self, now: datetime) -> None:
        await self.run(now)

    async def run(
        self, now: datetime | None = None, *, history: bool = False, window: int | None = None
    ) -> dict[str, int]:
        """`history=True`: salva gli eventi di tutta la finestra (dopo il warm-up), non solo la coda."""
        p = self.params
        counts: dict[str, int] = {}
        for tf in TIMEFRAMES:
            async with self.sm() as session:
                rows = await repo.get_candles(session, self.symbol, tf, window or p.window_bars)
                bars = [
                    Bar(c.ts_open, float(c.open), float(c.high), float(c.low), float(c.close))
                    for c in rows
                ]
                incomplete = sum(1 for c in rows if not c.complete)
                res = analyze(bars, tf, p, None if history else max(0, len(bars) - p.persist_tail))
                res.snapshot["incomplete_bars"] = incomplete
                smc = analyze_smc(
                    bars,
                    tf,
                    self.smc_params,
                    None if history else max(0, len(bars) - p.persist_tail),
                )
                res.snapshot["smc"] = smc.snapshot
                fbars = [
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
                flow = analyze_flow(
                    fbars,
                    tf,
                    self.flow_params,
                    None if history else max(0, len(bars) - p.persist_tail),
                )
                res.snapshot["flow"] = flow.snapshot
                new = await save_events(session, self.symbol, res.events + smc.events + flow.events)
                await save_zones(session, self.symbol, smc.zones)
                await save_snapshot(
                    session,
                    self.symbol,
                    tf,
                    res.status,
                    res.snapshot,
                    bars[-1].ts if bars else None,
                )
                if new:
                    await notify(
                        session, {"type": "analysis", "timeframe": tf, "events": new[-10:]}
                    )
                await session.commit()
            counts[tf] = len(new)
        return counts


async def get_snapshots(session: AsyncSession, symbol: str) -> dict[str, Any]:
    q = select(AnalysisSnapshot).where(AnalysisSnapshot.symbol == symbol)
    out = {
        s.timeframe: {**s.data, "updated_at": s.updated_at.isoformat()}
        for s in (await session.execute(q)).scalars()
    }
    return {tf: out.get(tf) for tf in TIMEFRAMES}


async def get_chart(
    session: AsyncSession, symbol: str, tf: str, limit: int, until: datetime | None = None
) -> dict[str, Any]:
    """Dati per il grafico: candele + zone + eventi SMC nell'intervallo visibile."""
    rows = await repo.get_candles(session, symbol, tf, limit + 60, until)
    ema_full = _ema([float(c.close) for c in rows], 21)
    rows = rows[-limit:]
    ema_v = ema_full[-len(rows) :] if rows else []
    if not rows:
        return {"symbol": symbol, "timeframe": tf, "candles": [], "zones": [], "events": []}
    first, last = rows[0].ts_open, rows[-1].ts_open
    zq = (
        select(SMCZone)
        .where(SMCZone.symbol == symbol, SMCZone.timeframe == tf, SMCZone.formed_ts <= last)
        .where((SMCZone.closed_ts.is_(None)) | (SMCZone.closed_ts >= first))
        .order_by(SMCZone.formed_ts.desc())
        .limit(120)
    )
    eq = (
        select(AnalysisEvent)
        .where(
            AnalysisEvent.symbol == symbol,
            AnalysisEvent.timeframe == tf,
            AnalysisEvent.category.in_(("smc", "flow")),
            AnalysisEvent.ts >= first,
        )
        .order_by(AnalysisEvent.ts)
        .limit(600)
    )
    return {
        "symbol": symbol,
        "timeframe": tf,
        "ema21": ema_v,
        "levels": await _levels(session, symbol, tf),
        "signals": await _active_signals(session, symbol, tf),
        "candles": [
            {
                "t": c.ts_open.isoformat(),
                "o": float(c.open),
                "h": float(c.high),
                "l": float(c.low),
                "c": float(c.close),
            }
            for c in rows
        ],
        "zones": [
            {
                "kind": z.kind,
                "direction": z.direction,
                "top": float(z.top),
                "bottom": float(z.bottom),
                "anchor_ts": z.anchor_ts.isoformat(),
                "formed_ts": z.formed_ts.isoformat(),
                "state": z.state,
                "fill_pct": None if z.fill_pct is None else float(z.fill_pct),
                "retest_count": z.retest_count,
                "closed_ts": z.closed_ts.isoformat() if z.closed_ts else None,
                "details": z.details,
            }
            for z in (await session.execute(zq)).scalars()
        ],
        "events": [
            {
                "ts": e.ts.isoformat(),
                "kind": e.kind,
                "direction": e.direction,
                "price": float(e.price),
                "details": e.details,
            }
            for e in (await session.execute(eq)).scalars()
        ],
    }


async def get_zones(
    session: AsyncSession,
    symbol: str,
    timeframe: str | None,
    kind: str | None,
    state: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    q = select(SMCZone).where(SMCZone.symbol == symbol)
    if timeframe:
        q = q.where(SMCZone.timeframe == timeframe)
    if kind:
        q = q.where(SMCZone.kind == kind)
    if state:
        q = q.where(SMCZone.state == state)
    q = q.order_by(SMCZone.formed_ts.desc()).limit(limit)
    return [
        {
            "timeframe": z.timeframe,
            "kind": z.kind,
            "direction": z.direction,
            "top": str(z.top),
            "bottom": str(z.bottom),
            "state": z.state,
            "fill_pct": None if z.fill_pct is None else str(z.fill_pct),
            "retest_count": z.retest_count,
            "anchor_ts": z.anchor_ts.isoformat(),
            "formed_ts": z.formed_ts.isoformat(),
            "closed_ts": z.closed_ts.isoformat() if z.closed_ts else None,
            "details": z.details,
            "params_version": z.params_version,
        }
        for z in (await session.execute(q)).scalars()
    ]


async def get_events(
    session: AsyncSession, symbol: str, timeframe: str | None, category: str | None, limit: int
) -> list[dict[str, Any]]:
    q = select(AnalysisEvent).where(AnalysisEvent.symbol == symbol)
    if timeframe:
        q = q.where(AnalysisEvent.timeframe == timeframe)
    if category:
        q = q.where(AnalysisEvent.category == category)
    q = q.order_by(AnalysisEvent.ts.desc(), AnalysisEvent.id.desc()).limit(limit)
    return [
        {
            "timeframe": e.timeframe,
            "ts": e.ts.isoformat(),
            "category": e.category,
            "kind": e.kind,
            "direction": e.direction,
            "price": str(e.price),
            "details": e.details,
            "params_version": e.params_version,
        }
        for e in (await session.execute(q)).scalars()
    ]


async def _levels(session: AsyncSession, symbol: str, tf: str) -> dict[str, list[dict[str, Any]]]:
    """Supporti/resistenze: ultimi swing (analisi tecnica) non ancora superati dal prezzo attuale."""
    snap = (
        await session.execute(
            select(AnalysisSnapshot).where(
                AnalysisSnapshot.symbol == symbol, AnalysisSnapshot.timeframe == tf
            )
        )
    ).scalar_one_or_none()
    if snap is None or snap.status != "ok":
        return {"resistance": [], "support": []}
    d: dict[str, Any] = dict(snap.data)
    close = float(d.get("close", 0))
    res = [
        {"price": float(x["price"]), "ts": x["ts"]}
        for x in d.get("swing_highs", [])
        if float(x["price"]) > close
    ]
    sup = [
        {"price": float(x["price"]), "ts": x["ts"]}
        for x in d.get("swing_lows", [])
        if float(x["price"]) < close
    ]
    return {"resistance": res, "support": sup}


async def _active_signals(session: AsyncSession, symbol: str, tf: str) -> list[dict[str, Any]]:
    from davicash.models import Signal

    rows = (
        (
            await session.execute(
                select(Signal).where(
                    Signal.symbol == symbol,
                    Signal.timeframe == tf,
                    Signal.status.in_(("pending", "open", "tp1", "tp2")),
                )
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": x.id,
            "direction": x.direction,
            "status": x.status,
            "entry": float(x.entry),
            "sl": float(x.sl),
            "tp1": float(x.tp1),
            "tp2": float(x.tp2),
            "tp3": float(x.tp3),
            "score": float(x.score),
            "created_ts": x.created_ts.isoformat(),
        }
        for x in rows
    ]
