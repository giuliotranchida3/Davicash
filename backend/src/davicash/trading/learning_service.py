"""Ciclo di vita delle proposte di modifica della strategia (nessuna applicazione automatica)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.core import appconfig
from davicash.models import BacktestRun, StrategyVersion
from davicash.news.service import load_events
from davicash.trading.backtest import FAMILIES, run_backtest
from davicash.trading.backtest_job import BacktestDataError, load_inputs
from davicash.trading.learning import analyze_trades, apply_changes, verdict
from davicash.trading.params import InstrumentSpec, RiskParams, SimParams, StrategyParams

log = structlog.get_logger()


async def ensure_active(session: AsyncSession) -> StrategyVersion:
    cur = (
        (await session.execute(select(StrategyVersion).where(StrategyVersion.status == "active")))
        .scalars()
        .first()
    )
    if cur is None:
        strat = await appconfig.load(session, "strategy")
        cur = StrategyVersion(
            name="strategia attiva (base)",
            params={"weights": strat.weights},
            status="active",
            rationale={"origin": "configurazione iniziale"},
        )
        session.add(cur)
        await session.flush()
    return cur


async def analyze_backtest(session: AsyncSession, backtest_id: int) -> dict[str, Any]:
    run = (
        await session.execute(select(BacktestRun).where(BacktestRun.id == backtest_id))
    ).scalar_one_or_none()
    if run is None or run.status != "done":
        raise ValueError("backtest non trovato o non completato")
    strat: StrategyParams = await appconfig.load(session, "strategy")
    base = await ensure_active(session)
    res = analyze_trades(run.trades, FAMILIES, strat.weights)
    created = []
    for ch in res["proposed_changes"]:
        w = apply_changes(strat.weights, [ch])
        sv = StrategyVersion(
            name=f"+{ch['increase']} −{ch['decrease']}",
            params={"weights": w},
            status="proposed",
            parent_id=base.id,
            rationale={
                "change": ch,
                "backtest_id": backtest_id,
                "trades_analyzed": res["trades_analyzed"],
            },
        )
        session.add(sv)
        await session.flush()
        created.append(sv.id)
    out: dict[str, Any] = {**res, "proposal_ids": created}
    return out


def _split(start: datetime, end: datetime, oos: float) -> datetime:
    return start + (end - start) * (1 - oos)


async def run_proposal_backtest(
    sm: async_sessionmaker[AsyncSession],
    symbol: str,
    proposal_id: int,
    tf: str,
    start: datetime,
    end: datetime,
    oos_fraction: float,
) -> None:
    try:
        async with sm() as s:
            prop = (
                await s.execute(select(StrategyVersion).where(StrategyVersion.id == proposal_id))
            ).scalar_one()
            strat: StrategyParams = await appconfig.load(s, "strategy")
            risk: RiskParams = await appconfig.load(s, "risk")
            inst: InstrumentSpec = await appconfig.load(s, "instrument")
            sim: SimParams = await appconfig.load(s, "sim")
            decay = await appconfig.load(s, "decay")
            radar = await appconfig.load(s, "radar")
            pw: dict[str, Any] = dict(prop.params)
            cand = strat.with_weights(**pw["weights"])
            cand.validate()
            bars, cov = await load_inputs(s, symbol, tf, start, end, strat, radar)
            events = await load_events(s, start, end)
        cut = _split(start, end, oos_fraction)

        def run(p: StrategyParams, a: datetime, b: datetime) -> dict[str, Any]:
            r = run_backtest(bars, tf, a, b, p, risk, inst, sim, events, None, cov, decay, radar)
            overall: dict[str, Any] = r.report["overall"]
            return overall

        def all_runs() -> dict[str, Any]:
            return {
                "in_sample": {
                    "baseline": run(strat, start, cut),
                    "candidate": run(cand, start, cut),
                },
                "out_of_sample": {
                    "baseline": run(strat, cut, end),
                    "candidate": run(cand, cut, end),
                },
            }

        res = await asyncio.to_thread(all_runs)
        v = verdict(res["out_of_sample"]["baseline"], res["out_of_sample"]["candidate"])
        results = {
            **res,
            "verdict": v,
            "tf": tf,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "split": cut.isoformat(),
            "oos_fraction": oos_fraction,
            "coverage": cov,
            "status": "done",
            "note": "il verdetto si basa SOLO sul periodo fuori campione; non garantisce performance future",
        }
        async with sm() as s:
            await s.execute(
                update(StrategyVersion)
                .where(StrategyVersion.id == proposal_id)
                .values(status="backtested", results=results)
            )
            await s.commit()
    except BacktestDataError as exc:
        await _mark(sm, proposal_id, {"status": "failed", "error": str(exc)[:300]})
    except Exception as exc:
        log.exception("proposal_backtest_failed")
        await _mark(
            sm, proposal_id, {"status": "failed", "error": f"errore interno: {type(exc).__name__}"}
        )


async def _mark(sm: async_sessionmaker[AsyncSession], pid: int, results: dict[str, Any]) -> None:
    async with sm() as s:
        await s.execute(
            update(StrategyVersion).where(StrategyVersion.id == pid).values(results=results)
        )
        await s.commit()


class ApprovalError(Exception):
    pass


async def approve(
    session: AsyncSession, pid: int, confirm: bool, force: bool, who: str = "utente"
) -> dict[str, Any]:
    p = (
        await session.execute(select(StrategyVersion).where(StrategyVersion.id == pid))
    ).scalar_one_or_none()
    if p is None:
        raise ApprovalError("proposta non trovata")
    if not confirm:
        raise ApprovalError("serve la conferma esplicita (confirm=true)")
    if p.status != "backtested":
        raise ApprovalError(
            f"la proposta deve essere stata verificata con backtest fuori campione (stato: {p.status})"
        )
    results: dict[str, Any] = dict(p.results or {})
    v: dict[str, Any] = results.get("verdict", {})
    if not v.get("recommended") and not force:
        raise ApprovalError(
            "il verdetto fuori campione NON raccomanda questa modifica: per approvarla comunque serve force=true"
        )
    pparams: dict[str, Any] = dict(p.params)
    new = await appconfig.save(session, "strategy", {"weights": pparams["weights"]})
    await session.execute(
        update(StrategyVersion).where(StrategyVersion.status == "active").values(status="retired")
    )
    p.status, p.approved_at, p.approved_by = "active", datetime.now().astimezone(), who
    return {
        "id": pid,
        "status": "active",
        "weights": new["weights"],
        "forced": bool(force and not v.get("recommended")),
    }
