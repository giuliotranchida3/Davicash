"""Pagina RADAR: assemblaggio degli otto moduli (A-H) dai dati reali. Ogni modulo dichiara fonte e ultimo aggiornamento."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.api.trading import stats as stats_endpoint
from davicash.core import appconfig
from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.data import repository as repo
from davicash.models import BacktestRun, Setting, Signal
from davicash.radar.service import (
    load_macro,
    load_slippage,
    module_a,
    module_b,
    module_d_behaviour,
    snapshot_log,
)
from davicash.radar.trading import breaker_state, cost_view, excursion_record, excursion_stats
from davicash.trading.params import InstrumentSpec, RadarParams, RiskParams, SimParams
from davicash.trading.service import TradingService
from davicash.trading.walkforward import GateParams


async def stored_view(s: AsyncSession) -> dict[str, Any] | None:
    row = (await s.execute(select(Setting).where(Setting.key == "radar:view"))).scalar_one_or_none()
    return dict(row.value) if row else None


async def excursion_records(s: AsyncSession, limit: int = 500) -> list[dict[str, Any]]:
    rows = (
        (
            await s.execute(
                select(Signal)
                .where(Signal.filled.is_(True), Signal.status.like("closed%"))
                .order_by(Signal.id.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    out = []
    for x in rows:
        rec = excursion_record(
            {
                "id": x.id,
                "result": x.result,
                "opened_ts": x.opened_ts,
                "direction": x.direction,
                "timeframe": x.timeframe,
                "strategy_version": x.strategy_version,
                "status": x.status,
            }
        )
        if rec:
            out.append(rec)
    return out


async def latest_walkforward(s: AsyncSession) -> dict[str, Any]:
    runs = (
        (
            await s.execute(
                select(BacktestRun)
                .where(BacktestRun.label.like("WF%"))
                .order_by(BacktestRun.id.desc())
                .limit(1)
            )
        )
        .scalars()
        .all()
    )
    if not runs:
        return {
            "state": "never",
            "message": "Walk-Forward Gate mai eseguito: la strategia NON è validata",
            "gate": GateParams().to_dict(),
        }
    r = runs[0]
    base = {
        "run_id": r.id,
        "created_at": r.created_at.isoformat(),
        "status": r.status,
        "tf": r.tf,
        "start": r.start.isoformat(),
        "end": r.end.isoformat(),
    }
    if r.status == "running":
        return {**base, "state": "running", "message": "Walk-Forward in corso"}
    if r.status == "failed":
        return {**base, "state": "failed", "message": r.error or "fallito"}
    return {**base, "state": "done", **dict(r.report)}


async def build_radar(s: AsyncSession, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    cfg = get_settings()
    p: RadarParams = await appconfig.load(s, "radar")
    risk: RiskParams = await appconfig.load(s, "risk")
    sim: SimParams = await appconfig.load(s, "sim")
    inst: InstrumentSpec = await appconfig.load(s, "instrument")
    view = await stored_view(s)
    evaluated = view.get("evaluated_at") if view else None
    age = (now - datetime.fromisoformat(evaluated)).total_seconds() if evaluated else None
    hb = await repo.get_heartbeat(s, "feed")
    raw_spread = hb.detail.get("spread") if hb else None
    spread: dict[str, Any] | None = dict(raw_spread) if isinstance(raw_spread, dict) else None
    svc = TradingService(get_sessionmaker(), cfg.symbol)
    acct = await svc.account_state(s, now)
    records = await excursion_records(s)
    no_view = {
        "available": False,
        "reason": "il motore non ha ancora prodotto una valutazione del Radar",
    }
    return {
        "now": now.isoformat(),
        "symbol": cfg.symbol,
        "enabled": p.enabled,
        "view": {
            "evaluated_at": evaluated,
            "age_s": round(age) if age is not None else None,
            "stale": age is None or age > 1800,
            "asof": view.get("asof") if view else None,
        },
        "params": p.to_dict(),
        "modules": {
            "A": await module_a(s, now, p),
            "B": await module_b(s, now),
            "C": {
                "levels": view["levels"] if view else no_view,
                "bias": view["bias"] if view else no_view,
                "price": view.get("price") if view else None,
                "source": "candele M15/H1/H4 salvate (provider: " + cfg.data_provider + ")",
                "note": "Il bias non aggiunge punti (il contesto HTF è già nel punteggio): può solo penalizzare.",
            },
            "D": {
                "volatility": view["vol"] if view else no_view,
                "regime": view["regime"] if view else no_view,
                "sessions": await module_d_behaviour(s, cfg.symbol, now),
            },
            "E": {
                "macro": await load_macro(s, cfg.symbol, p),
                "slippage": await load_slippage(s),
                "log": await snapshot_log(s),
            },
            "F": {
                "costs": cost_view(sim, risk, inst, spread),
                "breaker": breaker_state(acct.realized_pnl_today, risk),
                "risk": {
                    "capital": risk.capital,
                    "risk_per_trade_pct": risk.risk_per_trade_pct,
                    "daily_loss_limit_pct": risk.daily_loss_limit_pct,
                    "max_concurrent": risk.max_concurrent,
                    "tp_split": list(risk.tp_split),
                },
            },
            "G": {
                "stats": await stats_endpoint(days=90, timeframe=None, session=s),
                "walkforward": await latest_walkforward(s),
            },
            "H": excursion_stats(records),
        },
    }
