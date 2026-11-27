"""Servizio operativo: valuta i segnali sui dati reali nel DB, li salva, ne segue il ciclo di vita e accoda le notifiche.

Modalità: ANALYSIS (solo valutazione, nessun segnale/trade/notifica operativa) · PAPER (segnali e trade simulati) ·
LIVE (NON implementata: rifiutata ovunque). Non esiste alcun codice che invii ordini a un broker.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.analysis.flow.types import FBar
from davicash.analysis.spread import trading_day
from davicash.core import appconfig
from davicash.data import repository as repo
from davicash.data.pubsub import notify as pg_notify
from davicash.data.timeframes import TF_MINUTES, session_origin
from davicash.models import Candle, Setting, Signal, SignalEvent, SystemEvent, SystemHeartbeat
from davicash.news.engine import NewsParams, blackout
from davicash.news.service import load_events
from davicash.notify import messages as msg
from davicash.notify.telegram import enqueue
from davicash.radar.adjust import RadarCtx
from davicash.radar.service import load_macro, load_slippage, save_snapshot, snapshot_payload
from davicash.radar.trading import breaker_state
from davicash.radar.view import build_view, radar_tfs
from davicash.trading.context import build_context
from davicash.trading.paper import SimEvent, TradeResult, simulate
from davicash.trading.params import (
    STRATEGY_VERSION,
    DecayParams,
    InstrumentSpec,
    RadarParams,
    RiskParams,
    SimParams,
    StrategyParams,
)
from davicash.trading.risk import AccountState, GateInputs, OpenPos, Target, TradePlan
from davicash.trading.signals import Decision, decide

log = structlog.get_logger()
ACTIVE = ("pending", "open", "tp1", "tp2")
WINDOW = {"M1": 900, "M5": 900, "M15": 900, "H1": 700, "H4": 400, "D1": 300}
EVENT_CATEGORY = {
    "entry": "entry_hit",
    "tp1": "tp1",
    "tp2": "tp2",
    "tp3": "tp3",
    "sl": "sl_hit",
    "be": "sl_hit",
    "cancelled": "cancelled",
    "expired": "cancelled",
    "invalidated": "cancelled",
    "liquidity_consumed": "cancelled",
}


def plan_from_dict(d: dict[str, Any]) -> TradePlan:
    internal = d.get("direction_internal") or ("bull" if d["direction"] == "BUY" else "bear")
    return TradePlan(
        internal,
        d["tf"],
        d["entry"],
        d["entry_type"],
        d["sl"],
        [Target(t["price"], t["source"], t["r"]) for t in d["targets"]],
        d["lots"],
        d["risk_amount"],
        d["risk_pct"],
        d["loss_per_lot"],
        d["spread"],
        d["slippage"],
        d["spread_source"],
        d["invalidation"],
        d["invalidation_source"],
        d["atr"],
        d["space_r"],
        tuple(d["entry_zone"]) if d.get("entry_zone") else None,
        list(d.get("notes", [])),
        liquidity_ref=d.get("liquidity_ref"),
        liquidity_source=d.get("liquidity_source", ""),
    )


def _fb(c: Candle) -> FBar:
    return FBar(
        c.ts_open, float(c.open), float(c.high), float(c.low), float(c.close), float(c.volume or 0)
    )


def decision_json(d: Decision, mode: str) -> dict[str, Any]:
    return {
        "kind": d.kind,
        "tf": d.tf,
        "asof_ts": d.asof_ts.isoformat(),
        "text": d.text,
        "direction": d.direction,
        "score": d.score,
        "level": d.level,
        "scores": d.scores,
        "reasons": d.reasons,
        "blocks": d.blocks,
        "warnings": d.warnings,
        "explanation": d.explanation,
        "families": d.families,
        "radar": d.radar,
        "mode": mode,
        "plan": d.plan.to_dict() if d.plan else None,
        "confs": {
            k: {"label": c.label, "points": c.points, "max": c.max_points, "note": c.note}
            for k, c in d.confs.items()
        },
    }


class TradingService:
    def __init__(
        self, sm: async_sessionmaker[AsyncSession], symbol: str, default_mode: str = "paper"
    ) -> None:
        self.sm, self.symbol, self.default_mode = sm, symbol, default_mode

    # ---------- stato del conto e dei gate ----------
    async def account_state(self, s: AsyncSession, now: datetime) -> AccountState:
        act = (await s.execute(select(Signal).where(Signal.status.in_(ACTIVE)))).scalars().all()
        day0 = session_origin(now)
        closed = (
            (
                await s.execute(
                    select(Signal).where(Signal.filled.is_(True), Signal.closed_ts >= day0)
                )
            )
            .scalars()
            .all()
        )
        return AccountState(
            realized_pnl_today=sum(float(x.pnl or 0) for x in closed),
            open_positions=[
                OpenPos(
                    "bull" if x.direction == "BUY" else "bear",
                    float(x.entry),
                    float(x.risk_amount),
                    x.timeframe,
                    x.fingerprint,
                )
                for x in act
            ],
        )

    async def gate_inputs(self, s: AsyncSession, now: datetime, news_p: NewsParams) -> GateInputs:
        hb = (
            await s.execute(select(SystemHeartbeat).where(SystemHeartbeat.component == "feed"))
        ).scalar_one_or_none()
        data_ok, spread, spread_median = False, None, None
        if hb is not None:
            hbd: dict[str, Any] = dict(hb.detail)
            st: dict[str, Any] = hbd.get("status", {})
            alive = now - hb.updated_at < timedelta(
                seconds=max(3 * float(hbd.get("poll_interval_s", 120)), 60)
            )
            data_ok = bool(
                alive and st.get("connection") == "connected" and st.get("freshness") == "fresh"
            )
            tick: dict[str, Any] = hbd.get("tick") or {}
            sp: dict[str, Any] = hbd.get("spread") or {}
            if sp.get("current"):
                # spread osservato dal tracker (solo quotazioni bid/ask reali e fresche)
                spread = float(sp["current"]["usd"])
                if sp.get("state") != "learning" and sp.get("median"):
                    spread_median = float(sp["median"]["usd"])
            elif tick.get("bid") and tick.get("ask") and "spread" not in hbd:
                spread = float(tick["ask"]) - float(tick["bid"])
        events = await load_events(s, now - timedelta(hours=3), now + timedelta(hours=3))
        bo = blackout(now, events, news_p)
        return GateInputs(
            data_ok=data_ok,
            spread_observed=spread,
            spread_median=spread_median,
            news_blackout=bo.reason if bo.active else None,
        )

    async def _load_bars(self, s: AsyncSession, tfs: set[str]) -> dict[str, list[FBar]]:
        return {
            tf: [_fb(c) for c in await repo.get_candles(s, self.symbol, tf, WINDOW[tf])]
            for tf in tfs
        }

    # ---------- valutazione ----------
    async def evaluate(self, now: datetime) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        async with self.sm() as s:
            mode = await appconfig.get_mode(s, self.default_mode)
            strat: StrategyParams = await appconfig.load(s, "strategy")
            risk: RiskParams = await appconfig.load(s, "risk")
            inst: InstrumentSpec = await appconfig.load(s, "instrument")
            sim: SimParams = await appconfig.load(s, "sim")
            news_p: NewsParams = await appconfig.load(s, "news")
            decay: DecayParams = await appconfig.load(s, "decay")
            radar_p: RadarParams = await appconfig.load(s, "radar")
        for tf in strat.signal_tfs:
            async with self.sm() as s:
                bars = await self._load_bars(
                    s, {tf, *strat.htf_map.get(tf, ()), *radar_tfs(radar_p)}
                )
                ctx = build_context(bars, strat, set(bars))
                S = ctx.states[tf]
                if not S.bars:
                    continue
                i = len(S.bars) - 1
                acct = await self.account_state(s, now)
                gates = await self.gate_inputs(s, now, news_p)
                view = build_view(
                    ctx,
                    S.close_ts[i],
                    radar_p,
                    strat.min_bars,
                    macro=await load_macro(s, self.symbol, radar_p),
                    slippage=await load_slippage(s),
                )
                dec = decide(ctx, tf, i, strat, risk, inst, acct, gates, RadarCtx(view, radar_p))
                await self._put_setting(s, "radar:view", {**view, "evaluated_at": now.isoformat()})
                payload = decision_json(dec, mode)
                await self._put_setting(
                    s, f"evaluation:{tf}", {**payload, "evaluated_at": now.isoformat()}
                )
                created = None
                if mode == "paper" and dec.kind == "signal":
                    created = await self._create_signal(
                        s, dec, S.close_ts[i], strat, risk, inst, sim, decay, mode
                    )
                if dec.radar.get("applied") and (
                    dec.kind == "signal" or (dec.kind == "blocked" and dec.radar.get("blocks"))
                ):
                    snap = snapshot_payload(
                        dec.kind, tf, STRATEGY_VERSION, payload, view, radar_p.to_dict()
                    )
                    payload["radar"]["snapshot_id"] = await save_snapshot(
                        s, S.close_ts[i], dec.kind, snap, created
                    )
                await s.commit()
                out.append({**payload, "signal_id": created})
        return out

    async def _create_signal(
        self,
        s: AsyncSession,
        d: Decision,
        created_ts: datetime,
        strat: StrategyParams,
        risk: RiskParams,
        inst: InstrumentSpec,
        sim: SimParams,
        decay: DecayParams,
        mode: str,
    ) -> int | None:
        assert d.plan is not None and d.fingerprint is not None
        p = d.plan
        valid_until = created_ts + timedelta(minutes=TF_MINUTES[d.tf] * strat.validity_bars)
        plan = p.to_dict()
        plan["direction_internal"] = p.direction
        vals = {
            "symbol": self.symbol,
            "timeframe": d.tf,
            "direction": d.direction,
            "status": "pending",
            "score": round(d.score, 2),
            "level": d.level,
            "bar_ts": d.asof_ts,
            "created_ts": created_ts,
            "valid_until": valid_until,
            "entry": round(p.entry, 5),
            "entry_type": p.entry_type,
            "sl": round(p.sl, 5),
            "tp1": round(p.tps[0], 5),
            "tp2": round(p.tps[1], 5),
            "tp3": round(p.tps[2], 5),
            "lots": p.lots,
            "risk_amount": round(p.risk_amount, 2),
            "risk_pct": round(p.risk_pct, 3),
            "mode": mode,
            "strategy_version": STRATEGY_VERSION,
            "fingerprint": d.fingerprint,
            "explanation": d.explanation,
            "families": d.families,
            "confs": decision_json(d, mode)["confs"],
            "plan": plan,
            "decision": {
                "scores": d.scores,
                "warnings": d.warnings,
                "level": d.level,
                "radar": d.radar,
            },
            "params_snapshot": {
                "strategy": strat.to_dict(),
                "risk": risk.to_dict(),
                "sim": sim.to_dict(),
                "decay": decay.to_dict(),
                "instrument": asdict(inst),
            },
        }
        res = await s.execute(
            insert(Signal)
            .values(**vals)
            .on_conflict_do_nothing(index_elements=["fingerprint"])
            .returning(Signal.id)
        )
        sid = res.scalar_one_or_none()
        if sid is None:
            return None
        await s.execute(
            insert(SignalEvent).values(
                signal_id=sid,
                ts=created_ts,
                type="created",
                price=round(p.entry, 5),
                lots=p.lots,
                note=f"{p.entry_type} {d.direction}",
            )
        )
        row = await self._row_dict(s, sid)
        cat = "new_signal_buy" if d.direction == "BUY" else "new_signal_sell"
        await enqueue(s, f"sig:{sid}:new", cat, msg.signal_text(row, "pending", mode), sid)
        await pg_notify(
            s,
            {
                "type": "signal",
                "id": int(sid),
                "event": "created",
                "direction": d.direction,
                "tf": d.tf,
            },
        )
        return int(sid)

    async def _row_dict(self, s: AsyncSession, sid: int) -> dict[str, Any]:
        x = (await s.execute(select(Signal).where(Signal.id == sid))).scalar_one()
        return signal_dict(x)

    async def _put_setting(self, s: AsyncSession, key: str, value: dict[str, Any]) -> None:
        stmt = insert(Setting).values(key=key, value=value)
        await s.execute(
            stmt.on_conflict_do_update(index_elements=["key"], set_={"value": stmt.excluded.value})
        )

    # ---------- circuit breaker ----------
    async def check_breaker(self, now: datetime) -> dict[str, Any]:
        """Limite di perdita giornaliero: se raggiunto registra l'evento (una volta al giorno), avvisa e annulla gli
        ordini NON ancora eseguiti. Le posizioni già aperte non vengono toccate."""
        async with self.sm() as s:
            risk: RiskParams = await appconfig.load(s, "risk")
            acct = await self.account_state(s, now)
            st = breaker_state(acct.realized_pnl_today, risk)
            if st["state"] == "tripped":
                day = trading_day(now)
                new = (
                    await s.execute(
                        insert(SystemEvent)
                        .values(
                            ts=now,
                            kind="circuit_breaker",
                            key=f"cb:{day}",
                            detail={**st, "day": day},
                        )
                        .on_conflict_do_nothing(index_elements=["key"])
                        .returning(SystemEvent.id)
                    )
                ).scalar_one_or_none()
                if new is not None:
                    await enqueue(
                        s,
                        f"cb:{day}",
                        "circuit_breaker",
                        msg.breaker_text(day, st["loss"], st["limit"], st["pct_used"]),
                    )
                for x in (
                    (
                        await s.execute(
                            select(Signal).where(
                                Signal.status == "pending", Signal.filled.is_(False)
                            )
                        )
                    )
                    .scalars()
                    .all()
                ):
                    why = "CIRCUIT BREAKER ATTIVATO: nuove aperture bloccate"
                    x.status, x.closed_ts, x.updated_at = "cancelled", now, now
                    x.result = {
                        **dict(x.result or {}),
                        "decay": {"reason_code": "circuit_breaker", "reason": why},
                    }
                    await s.execute(
                        insert(SignalEvent)
                        .values(
                            signal_id=x.id, ts=now, type="cancelled", price=None, lots=0, note=why
                        )
                        .on_conflict_do_nothing(index_elements=["signal_id", "ts", "type"])
                    )
                    await enqueue(
                        s,
                        f"sig:{x.id}:cancelled",
                        "cancelled",
                        msg.event_text(signal_dict(x), "cancelled", None, None, why),
                        x.id,
                    )
            await s.commit()
        return st

    # ---------- ciclo di vita ----------
    async def update_lifecycle(self, now: datetime) -> int:
        """Ricalcola l'esito dei segnali attivi con la STESSA simulazione del backtest sulle M1 reali; registra gli eventi nuovi."""
        changed = 0
        await self.check_breaker(now)
        async with self.sm() as s:
            ids = [
                r
                for (r,) in (
                    await s.execute(
                        select(Signal.id).where(Signal.status.in_(ACTIVE)).order_by(Signal.id)
                    )
                ).all()
            ]
        for sid in ids:
            async with self.sm() as s:
                x = (await s.execute(select(Signal).where(Signal.id == sid))).scalar_one()
                snap: dict[str, Any] = dict(x.params_snapshot)
                risk = RiskParams(
                    **{
                        **asdict(RiskParams()),
                        **{
                            k: (tuple(v) if isinstance(v, list) else v)
                            for k, v in snap["risk"].items()
                        },
                    }
                )
                sim = SimParams(**snap["sim"])
                decay = DecayParams(
                    **snap.get("decay", {})
                )  # segnali precedenti: valori predefiniti
                max_bars = int(snap["strategy"].get("validity_bars", 8))
                inst = InstrumentSpec(**snap["instrument"])
                plan = plan_from_dict(dict(x.plan))
                m1 = [
                    _fb(c)
                    for c in (
                        await s.execute(
                            select(Candle)
                            .where(
                                Candle.symbol == self.symbol,
                                Candle.timeframe == "M1",
                                Candle.ts_open >= x.created_ts,
                                Candle.ts_open <= now,
                            )
                            .order_by(Candle.ts_open)
                        )
                    ).scalars()
                ]
                res = simulate(
                    plan,
                    m1,
                    x.created_ts,
                    x.valid_until,
                    risk,
                    inst,
                    sim,
                    tf_minutes=TF_MINUTES[x.timeframe],
                    max_bars=max_bars,
                    decay=decay,
                )
                changed += await self._apply(s, x, res, plan, m1, now)
                await s.commit()
        return changed

    async def _apply(
        self,
        s: AsyncSession,
        x: Signal,
        res: TradeResult,
        plan: TradePlan,
        m1: list[FBar],
        now: datetime,
    ) -> int:
        known = {
            (e.ts, e.type)
            for e in (
                await s.execute(select(SignalEvent).where(SignalEvent.signal_id == x.id))
            ).scalars()
        }
        new_events: list[SimEvent] = [e for e in res.events if (e.ts, e.type) not in known]
        for e in new_events:
            await s.execute(
                insert(SignalEvent)
                .values(
                    signal_id=x.id,
                    ts=e.ts,
                    type=e.type,
                    price=e.price,
                    lots=e.lots,
                    note=e.note[:200],
                )
                .on_conflict_do_nothing(index_elements=["signal_id", "ts", "type"])
            )
        x.status, x.filled = res.status, res.filled
        x.opened_ts, x.closed_ts = res.entry_ts, res.exit_ts if res.final else None
        x.pnl = Decimal(str(round(res.pnl, 2))) if res.filled else None
        x.r_multiple = Decimal(str(round(res.r, 3))) if res.r is not None else None
        x.result = {
            "events": [e.to_dict() for e in res.events],
            "costs": res.costs,
            "ambiguous_bars": res.ambiguous_bars,
            "notes": res.notes,
            "lots_open": res.lots_open,
            "decay": res.decay,
            "mfe": res.mfe,
            "mae": res.mae,
            "risk_dist": res.risk_dist,
            "mgmt": res.mgmt,
        }
        x.updated_at = now
        row = signal_dict(x)
        if new_events:
            await pg_notify(
                s,
                {"type": "signal", "id": x.id, "event": new_events[-1].type, "status": res.status},
            )
        for e in new_events:
            cat = EVENT_CATEGORY.get(e.type)
            if cat is None:
                continue
            pnl = res.pnl if res.final and e.type in ("sl", "be", "tp3") else None
            await enqueue(
                s,
                f"sig:{x.id}:{e.type}",
                cat,
                msg.event_text(row, e.type, e.price, pnl, e.note),
                x.id,
            )
        if x.status == "pending" and m1 and not new_events:  # in avvicinamento
            last = m1[-1].c
            atr = float(plan.atr)
            if abs(last - plan.entry) <= 0.5 * atr and abs(last - plan.entry) > 0:
                await enqueue(
                    s,
                    f"sig:{x.id}:approach",
                    "approaching",
                    msg.approaching_text(row, last, abs(last - plan.entry) / atr),
                    x.id,
                )
        return len(new_events)

    async def still_valid(self, signal_id: int | None, category: str) -> bool:
        """Prima dell'invio: il segnale deve essere ancora in attesa di ingresso e non scaduto."""
        if signal_id is None:
            return False
        async with self.sm() as s:
            x = (await s.execute(select(Signal).where(Signal.id == signal_id))).scalar_one_or_none()
            return bool(x and x.status == "pending" and x.valid_until > datetime.now(UTC))


def signal_dict(x: Signal) -> dict[str, Any]:
    return {
        "id": x.id,
        "symbol": x.symbol,
        "timeframe": x.timeframe,
        "direction": x.direction,
        "status": x.status,
        "score": float(x.score),
        "level": x.level,
        "bar_ts": x.bar_ts.isoformat(),
        "created_ts": x.created_ts.isoformat(),
        "valid_until": x.valid_until.isoformat(),
        "entry": float(x.entry),
        "entry_type": x.entry_type,
        "sl": float(x.sl),
        "tp1": float(x.tp1),
        "tp2": float(x.tp2),
        "tp3": float(x.tp3),
        "lots": float(x.lots),
        "risk_amount": float(x.risk_amount),
        "risk_pct": float(x.risk_pct),
        "mode": x.mode,
        "strategy_version": x.strategy_version,
        "explanation": x.explanation,
        "families": x.families,
        "filled": x.filled,
        "opened_ts": x.opened_ts.isoformat() if x.opened_ts else None,
        "closed_ts": x.closed_ts.isoformat() if x.closed_ts else None,
        "pnl": float(x.pnl) if x.pnl is not None else None,
        "r_multiple": float(x.r_multiple) if x.r_multiple is not None else None,
        "result": x.result,
        "plan": x.plan,
        "decision": x.decision,
        "confs": x.confs,
    }
