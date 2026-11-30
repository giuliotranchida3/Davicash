"""Radar: letture dal database (slippage delle operazioni PAPER, ecc.). Il calcolo vero sta nei moduli puri."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.analysis.sessions import session_label
from davicash.core.config import get_settings
from davicash.data import repository as repo
from davicash.data.macro import load_series
from davicash.models import Candle, RadarSnapshot, Signal
from davicash.radar.correlation import macro_view
from davicash.radar.slippage import slippage_stats
from davicash.radar.snapshot import canonical, snapshot_id
from davicash.trading.params import RadarParams


async def slippage_records(s: AsyncSession, limit: int = 200) -> list[dict[str, Any]]:
    """Slippage delle operazioni PAPER eseguite: ingresso e uscite a stop. SIMULATO (modello), non reale."""
    rows = (
        (
            await s.execute(
                select(Signal)
                .where(Signal.filled.is_(True))
                .order_by(Signal.id.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    out: list[dict[str, Any]] = []
    for x in reversed(rows):
        try:
            out.extend(_signal_slippage(x))
        except (KeyError, TypeError, ValueError):
            continue  # dati incompleti (es. segnale precedente agli aggiornamenti): saltato, mai inventato né causa di errore
    return out


def _signal_slippage(x: Signal) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    plan: dict[str, Any] = dict(x.plan)
    res: dict[str, Any] = dict(x.result or {})
    events: list[dict[str, Any]] = list(res.get("events", []))
    entry = next((e for e in events if e["type"] == "entry" and e.get("price") is not None), None)
    if entry is None or x.opened_ts is None:
        return out
    out.append(
        {
            "signal_id": x.id,
            "ts": x.opened_ts.isoformat(),
            "session": session_label(x.opened_ts),
            "direction": x.direction,
            "kind": "entry",
            "requested": float(plan["entry"]),
            "executed": float(entry["price"]),
            "source": "simulated",
        }
    )
    for e in events:
        if e["type"] in ("sl", "be") and e.get("price") is not None:
            requested = float(plan["sl"]) if e["type"] == "sl" else float(entry["price"])
            out.append(
                {
                    "signal_id": x.id,
                    "ts": e["ts"],
                    "session": session_label(datetime.fromisoformat(e["ts"])),
                    "direction": x.direction,
                    "kind": "stop",
                    "requested": requested,
                    "executed": float(e["price"]),
                    "source": "simulated",
                }
            )
    return out


async def load_slippage(s: AsyncSession) -> dict[str, Any]:
    return slippage_stats(await slippage_records(s))


def snapshot_payload(
    kind: str,
    tf: str,
    strategy_version: str,
    decision: dict[str, Any],
    view: dict[str, Any],
    params: dict[str, Any],
) -> dict[str, Any]:
    """Contenuto DETERMINISTICO di uno snapshot: niente orologio di sistema, solo input e esito della decisione."""
    return {
        "strategy_version": strategy_version,
        "tf": tf,
        "asof": view.get("asof"),
        "decision": {
            "kind": kind,
            "direction": decision.get("direction"),
            "score": decision.get("score"),
            "blocks": decision.get("blocks"),
            "warnings": decision.get("warnings"),
        },
        "radar": decision.get("radar"),
        "view": view,
        "params": params,
    }


async def save_snapshot(
    s: AsyncSession, ts: datetime, kind: str, payload: dict[str, Any], signal_id: int | None = None
) -> str:
    """Registra lo snapshot (idempotente: stesso contenuto = stesso id). Se c'è un segnale, lo collega."""
    sid = snapshot_id(payload)
    await s.execute(
        insert(RadarSnapshot)
        .values(id=sid, ts=ts, kind=kind, signal_id=signal_id, payload=payload)
        .on_conflict_do_nothing(index_elements=["id"])
    )
    if signal_id is not None:
        await s.execute(
            update(RadarSnapshot)
            .where(RadarSnapshot.id == sid, RadarSnapshot.signal_id.is_(None))
            .values(signal_id=signal_id)
        )
    return sid


def verify(row: RadarSnapshot) -> bool:
    """Integrità: l'id deve coincidere con lo sha1 del contenuto canonico (se non coincide, lo snapshot è stato alterato)."""
    return snapshot_id(row.payload) == row.id


__all__ = [
    "canonical",
    "load_slippage",
    "save_snapshot",
    "slippage_records",
    "snapshot_payload",
    "verify",
]


async def load_macro(s: AsyncSession, symbol: str, p: RadarParams) -> dict[str, Any]:
    """DXY e US10Y rispetto all'oro. Fonte non collegata/senza dati = `pending_connection` dichiarato, nessun effetto."""
    cfg = get_settings()
    if not p.macro_enabled:
        return {
            "available": False,
            "configured": cfg.macro_provider != "none",
            "reason": "controllo macro disattivato nelle impostazioni",
        }
    configured = cfg.macro_provider != "none"
    hb = await repo.get_heartbeat(s, "macro")
    out: dict[str, Any] = {
        "configured": configured,
        "provider": cfg.macro_provider,
        "poll": dict(hb.detail) if hb else None,
        "reason": None,
    }
    if not configured:
        out["reason"] = (
            "provider macro non configurato (MACRO_PROVIDER=none): DXY e US10Y in attesa di collegamento"
        )
    gold = [
        (c.ts_open + timedelta(minutes=15), float(c.close))
        for c in reversed(
            (
                await s.execute(
                    select(Candle)
                    .where(
                        Candle.symbol == symbol,
                        Candle.timeframe == "M15",
                        Candle.complete.is_(True),
                    )
                    .order_by(Candle.ts_open.desc())
                    .limit(700)
                )
            )
            .scalars()
            .all()
        )
    ]
    for key, name, sym in (
        ("dxy", "DXY", cfg.macro_dxy_symbol),
        ("us10y", "US10Y", cfg.macro_us10y_symbol),
    ):
        series = await load_series(s, sym) if configured else []
        out[key] = macro_view(name, gold, series or None, p.corr_windows, p.corr_min_abs)
        if configured and not series:
            detail: dict[str, Any] = {k: v for k, v in hb.detail.items()} if hb else {}
            syms: dict[str, Any] = detail.get("symbols") or {}
            err = (syms.get(sym) or {}).get("error")
            out[key]["reason"] = f"nessun dato ricevuto per {sym}" + (
                f" (ultimo errore: {err})" if err else ""
            )
    out["available"] = any(out[k].get("available") for k in ("dxy", "us10y"))
    return out


# ======================================================================================
# Pagina RADAR: assemblaggio dei moduli A-E (F-H in radar/service_trading.py)
# ======================================================================================
from davicash.analysis.sessions import SESSIONS, build_sessions, killzone_state
from davicash.core import appconfig
from davicash.news.engine import NewsParams, blackout, relevant, window
from davicash.news.service import load_events
from davicash.radar.volatility import session_behaviour


async def module_a(s: AsyncSession, now: datetime, p: RadarParams) -> dict[str, Any]:
    from davicash.trading.params import DecayParams, StrategyParams

    en = {"tokyo": p.sess_tokyo, "london": p.sess_london, "newyork": p.sess_newyork}
    ks = killzone_state(now, en, p.post_kz_minutes)
    strat: StrategyParams = await appconfig.load(s, "strategy")
    dec: DecayParams = await appconfig.load(s, "decay")
    return {
        "enabled": en,
        "filter_on": p.session_filter,
        "active": ks["active"],
        "killzone_active": ks["killzone_active"],
        "post_killzone": ks["post_killzone"],
        "minutes_since_killzone_end": ks["minutes_since_killzone_end"],
        "post_kz_penalty": p.post_kz_penalty,
        "post_kz_minutes": p.post_kz_minutes,
        "time_decay": {
            "active": True,
            "validity_bars": strat.validity_bars,
            "tp1_before_entry": dec.tp1_before_entry,
            "liquidity_check": dec.liquidity_check,
        },
        "definitions": {
            sd.key: {
                "name": sd.name,
                "tz": sd.tz,
                "session": f"{sd.start:%H:%M}-{sd.end:%H:%M}",
                "killzone": f"{sd.kz_start:%H:%M}-{sd.kz_end:%H:%M}",
            }
            for sd in SESSIONS
        },
        "note": "Fasce orarie convenzionali (ora legale automatica). Il filtro, se attivo, blocca i nuovi segnali fuori dalle sessioni abilitate; dopo una Killzone il punteggio è ridotto.",
    }


async def module_b(s: AsyncSession, now: datetime) -> dict[str, Any]:
    """Notizie ad alto impatto e blackout. Se la fonte non risponde lo dichiara (stato del calendario)."""
    p: NewsParams = await appconfig.load(s, "news")
    events = await load_events(s, now - timedelta(hours=3), now + timedelta(hours=72))
    bo = blackout(now, events, p)
    rows = []
    for e in events:
        if e.status != "confirmed" and e.impact != "high":
            continue
        rel = relevant(e, p)
        if not rel and e.status == "confirmed":
            continue
        b, a = window(e, p)
        mins = (e.ts - now).total_seconds() / 60
        state = (
            (
                "blackout"
                if rel and e.ts - b <= now <= e.ts + a
                else "in arrivo"
                if now < e.ts - b
                else "concluso"
            )
            if rel
            else "indiscrezione (non sospende i segnali)"
        )
        rows.append(
            {
                "title": e.title,
                "currency": e.currency,
                "impact": e.impact,
                "ts": e.ts.isoformat(),
                "minutes_to": round(mins),
                "window": {
                    "before_min": int(b.total_seconds() // 60),
                    "after_min": int(a.total_seconds() // 60),
                },
                "state": state,
                "status": e.status,
                "source": e.source,
            }
        )
    hb = await repo.get_heartbeat(s, "news")
    age = (now - hb.updated_at).total_seconds() / 60 if hb else None
    healthy = bool(hb and hb.status == "ok" and age is not None and age < 180)
    return {
        "enabled": p.enabled,
        "blackout": {
            "active": bo.active,
            "reason": bo.reason,
            "ends": bo.ends.isoformat() if bo.ends else None,
        },
        "window": {
            "before_min": p.before_min,
            "after_min": p.after_min,
            "min_impact": p.min_impact,
            "currencies": list(p.currencies),
        },
        "events": rows[:25],
        "source": {
            "name": "calendario ForexFactory (faireconomy)",
            "healthy": healthy,
            "status": hb.status if hb else "mai aggiornato",
            "age_min": round(age) if age is not None else None,
            "error": dict(hb.detail).get("error") if hb else None,
            "problem": None
            if healthy
            else "FONTE NOTIZIE NON AGGIORNATA: il filtro notizie potrebbe non vedere eventi recenti",
        },
        "note": "Il calendario non fornisce il valore «actual». Le indiscrezioni (non confermate) si mostrano ma non sospendono mai i segnali.",
    }


async def module_d_behaviour(s: AsyncSession, symbol: str, now: datetime) -> dict[str, Any]:
    rows = (
        (
            await s.execute(
                select(Candle)
                .where(
                    Candle.symbol == symbol,
                    Candle.timeframe == "M15",
                    Candle.complete.is_(True),
                    Candle.ts_open >= now - timedelta(days=14),
                )
                .order_by(Candle.ts_open)
            )
        )
        .scalars()
        .all()
    )
    bars = [(c.ts_open, float(c.open), float(c.high), float(c.low), float(c.close)) for c in rows]
    res = build_sessions(bars, now, now - timedelta(days=14), now, 15)
    return {
        "by_session": session_behaviour(res["sessions"], 10),
        "candles_used": len(bars),
        "window_days": 14,
        "source": "candele M15 salvate",
        "kind": "observed",
    }


async def snapshot_log(s: AsyncSession) -> dict[str, Any]:
    from sqlalchemy import func

    total = (await s.execute(select(func.count()).select_from(RadarSnapshot))).scalar_one()
    last = (
        (await s.execute(select(RadarSnapshot).order_by(RadarSnapshot.ts.desc()).limit(20)))
        .scalars()
        .all()
    )
    bad = [r.id for r in last if not verify(r)]
    return {
        "state": "ok" if not bad else "ALTERATO",
        "count": total,
        "last_id": last[0].id if last else None,
        "last_ts": last[0].ts.isoformat() if last else None,
        "integrity_checked": len(last),
        "integrity_failures": bad,
        "note": "Ogni snapshot ha un identificativo = sha1 del suo contenuto: stessi input, stesso id; se il contenuto cambia, l'integrità fallisce.",
    }
