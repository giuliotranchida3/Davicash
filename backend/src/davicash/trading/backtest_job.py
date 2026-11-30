"""Esecuzione dei backtest sui dati storici REALI nel DB, con verifica di sufficienza dei dati."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.analysis.flow.types import FBar
from davicash.core import appconfig
from davicash.data import repository as repo
from davicash.data.timeframes import TF_MINUTES
from davicash.models import BacktestRun
from davicash.news.engine import NewsParams
from davicash.news.service import load_events
from davicash.radar.view import radar_tfs
from davicash.trading.backtest import coverage_report, run_backtest
from davicash.trading.params import (
    InstrumentSpec,
    RadarParams,
    RiskParams,
    SimParams,
    StrategyParams,
)

log = structlog.get_logger()
PERIODS = {"30d": 30, "90d": 90, "6m": 182, "1y": 365}
BACKTEST_TFS = ("M5", "M15", "H1", "H4")


class BacktestDataError(Exception):
    pass


def _fb(c: Any) -> FBar:
    return FBar(
        c.ts_open, float(c.open), float(c.high), float(c.low), float(c.close), float(c.volume or 0)
    )


def resolve_period(
    period: str, start: datetime | None, end: datetime | None, now: datetime
) -> tuple[datetime, datetime]:
    if period == "custom":
        if start is None or end is None or start.tzinfo is None or end.tzinfo is None:
            raise BacktestDataError("periodo personalizzato: servono start e end con fuso orario")
        if end <= start:
            raise BacktestDataError("end deve essere successivo a start")
        return start.astimezone(UTC), end.astimezone(UTC)
    if period not in PERIODS:
        raise BacktestDataError(f"periodo sconosciuto: {period}")
    e = (end or now).astimezone(UTC).replace(second=0, microsecond=0)
    return e - timedelta(days=PERIODS[period]), e


async def load_inputs(
    session: AsyncSession,
    symbol: str,
    tf: str,
    start: datetime,
    end: datetime,
    strat: StrategyParams,
    radar: RadarParams | None = None,
) -> tuple[dict[str, list[FBar]], dict[str, Any]]:
    """Carica i dati e verifica che bastino. Solleva BacktestDataError con il motivo se non bastano."""
    need = {tf, *strat.htf_map.get(tf, ())}
    extra = (
        (radar_tfs(radar) - need) if radar is not None else set()
    )  # TF del Radar: se mancano il Radar dichiara «n/d», nessun errore
    warm = max(strat.min_bars * TF_MINUTES[t] for t in need | extra) * 1.5
    from_ = start - timedelta(minutes=warm)
    bars: dict[str, list[FBar]] = {}
    for t in extra:
        bars[t] = [_fb(c) for c in await repo.load_range(session, symbol, t, from_, end)]
    for t in need:
        bars[t] = [_fb(c) for c in await repo.load_range(session, symbol, t, from_, end)]
        before = sum(1 for b in bars[t] if b.ts < start)
        if before < strat.min_bars:
            raise BacktestDataError(
                f"storico insufficiente per {t}: {before}/{strat.min_bars} barre prima dell'inizio del periodo "
                f"(servono dati da almeno {from_:%Y-%m-%d}; eseguire un backfill più lungo)"
            )
    m1 = await repo.load_range(session, symbol, "M1", start, end)
    cov = coverage_report({c.ts_open for c in m1}, start, end)
    if not cov["sufficient"]:
        raise BacktestDataError(
            f"dati M1 insufficienti nel periodo: {cov['fraction'] * 100:.1f}% dei minuti di mercato (minimo 95%)"
        )
    bars["M1"] = [_fb(c) for c in m1]
    return bars, cov


async def run_job(
    sm: async_sessionmaker[AsyncSession],
    symbol: str,
    run_id: int,
    tf: str,
    start: datetime,
    end: datetime,
    strat: StrategyParams,
    risk: RiskParams,
    inst: InstrumentSpec,
    sim: SimParams,
    news_p: NewsParams,
) -> None:
    try:
        async with sm() as s:
            radar = await appconfig.load(s, "radar")
            bars, cov = await load_inputs(s, symbol, tf, start, end, strat, radar)
            events = await load_events(s, start - timedelta(hours=3), end + timedelta(hours=3))
            decay = await appconfig.load(s, "decay")
        res = await asyncio.to_thread(
            run_backtest,
            bars,
            tf,
            start,
            end,
            strat,
            risk,
            inst,
            sim,
            events,
            news_p,
            cov,
            decay,
            radar,
        )
        d = res.to_dict()
        d["assumptions"].append(
            f"filtro notizie applicato su {len(events)} eventi registrati nel periodo"
            if events
            else "filtro notizie NON applicato: nessun evento storico registrato per il periodo (il calendario è disponibile solo dalla data di attivazione)"
        )
        d["report"]["equity"] = d["equity"]
        async with sm() as s:
            await s.execute(
                update(BacktestRun)
                .where(BacktestRun.id == run_id)
                .values(
                    status="done",
                    report=d["report"],
                    coverage=d["coverage"],
                    decisions=d["decisions"],
                    assumptions=d["assumptions"],
                    trades=d["trades"],
                    params=d["params"],
                )
            )
            await s.commit()
    except BacktestDataError as exc:
        await _fail(sm, run_id, str(exc))
    except Exception as exc:
        log.exception("backtest_failed")
        await _fail(sm, run_id, f"errore interno: {type(exc).__name__}")


async def _fail(sm: async_sessionmaker[AsyncSession], run_id: int, msg: str) -> None:
    async with sm() as s:
        await s.execute(
            update(BacktestRun)
            .where(BacktestRun.id == run_id)
            .values(status="failed", error=msg[:400])
        )
        await s.commit()


async def create_run(
    session: AsyncSession, tf: str, start: datetime, end: datetime, label: str
) -> int:
    running = (
        await session.execute(select(BacktestRun.id).where(BacktestRun.status == "running"))
    ).first()
    if running:
        raise BacktestDataError("un backtest è già in esecuzione")
    r = BacktestRun(status="running", tf=tf, start=start, end=end, label=label[:80])
    session.add(r)
    await session.flush()
    return int(r.id)


async def run_wf_job(
    sm: async_sessionmaker[AsyncSession],
    symbol: str,
    run_id: int,
    tf: str,
    start: datetime,
    end: datetime,
    k: int,
    oos_fraction: float,
    strat: StrategyParams,
    risk: RiskParams,
    inst: InstrumentSpec,
    sim: SimParams,
    news_p: NewsParams,
) -> None:
    """Walk-Forward Gate in background. Il risultato (criteri, verdetto, finestre) è salvato nel report della corsa."""
    from davicash.trading.walkforward import run_walk_forward

    try:
        async with sm() as s:
            radar = await appconfig.load(s, "radar")
            bars, cov = await load_inputs(s, symbol, tf, start, end, strat, radar)
            events = await load_events(s, start - timedelta(hours=3), end + timedelta(hours=3))
            decay = await appconfig.load(s, "decay")
        gate = await asyncio.to_thread(
            run_walk_forward,
            bars,
            tf,
            start,
            end,
            k,
            oos_fraction,
            strat,
            risk,
            inst,
            sim,
            events,
            news_p,
            decay,
            radar,
        )
        gate["coverage"] = cov
        async with sm() as s:
            await s.execute(
                update(BacktestRun)
                .where(BacktestRun.id == run_id)
                .values(
                    status="done",
                    report=gate,
                    coverage=cov,
                    params={"kind": "walkforward", "folds": k, "oos_fraction": oos_fraction},
                    assumptions=[
                        "parametri fissi: il test misura la stabilità fuori campione, non ottimizza",
                        "nessun lookahead: stesso motore del live (decide/simulate)",
                        "risultati NON garantiscono performance future",
                    ],
                )
            )
            await s.commit()
    except BacktestDataError as exc:
        await _fail(sm, run_id, str(exc))
    except Exception as exc:
        log.exception("walkforward_failed")
        await _fail(sm, run_id, f"errore interno: {type(exc).__name__}")
