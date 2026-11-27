"""API operative: riepilogo, segnali, giornale, statistiche, backtest, impostazioni, notizie, notifiche."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.api.market import feed_snapshot
from davicash.api.security import require_auth
from davicash.core import appconfig
from davicash.core.config import get_settings
from davicash.core.db import get_session, get_sessionmaker
from davicash.data.market_hours import is_market_open
from davicash.data.timeframes import session_origin
from davicash.models import (
    AnalysisSnapshot,
    BacktestRun,
    Candle,
    Notification,
    Setting,
    Signal,
    SignalEvent,
)
from davicash.news.engine import NewsParams, blackout, upcoming
from davicash.news.service import FaireEconomyProvider, add_manual, load_events, refresh
from davicash.notify.telegram import TelegramClient, enqueue
from davicash.trading.backtest import FAMILIES
from davicash.trading.backtest_job import (
    BACKTEST_TFS,
    BacktestDataError,
    create_run,
    resolve_period,
    run_job,
)
from davicash.trading.direction import general_direction
from davicash.trading.params import INSTRUMENT_PRESETS, STRATEGY_VERSION
from davicash.trading.service import ACTIVE, signal_dict
from davicash.trading.stats import TradeRec, full_report

NOT_FILLED_FINAL = ("cancelled", "expired", "invalidated", "liquidity_consumed")

router = APIRouter(dependencies=[Depends(require_auth)])
_bg: set[asyncio.Task[None]] = set()


def _err(exc: Exception) -> HTTPException:
    return HTTPException(400, str(exc))


# ---------------- riepilogo ----------------
@router.get("/summary")
async def summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    s = get_settings()
    now = datetime.now(UTC)
    feed = await feed_snapshot(session)
    tick = (feed.get("tick") or {}) if feed.get("available") else {}
    mid = float(tick["mid"]) if tick.get("mid") else None
    bid = float(tick["bid"]) if tick.get("bid") else None
    ask = float(tick["ask"]) if tick.get("ask") else None
    first = (
        await session.execute(
            select(Candle)
            .where(
                Candle.symbol == s.symbol,
                Candle.timeframe == "M1",
                Candle.ts_open >= session_origin(now),
            )
            .order_by(Candle.ts_open)
            .limit(1)
        )
    ).scalar_one_or_none()
    change = None
    if first is not None and mid is not None:
        o = float(first.open)
        change = {
            "abs": mid - o,
            "pct": 100 * (mid - o) / o,
            "reference": float(first.open),
            "since": first.ts_open.isoformat(),
            "basis": "dall'apertura della sessione di trading (17:00 New York)",
        }
    snaps = {
        x.timeframe: x.data
        for x in (
            await session.execute(
                select(AnalysisSnapshot).where(AnalysisSnapshot.symbol == s.symbol)
            )
        ).scalars()
    }
    strat = await appconfig.load(session, "strategy")
    evals = {}
    for tf in strat.signal_tfs:
        row = (
            await session.execute(select(Setting).where(Setting.key == f"evaluation:{tf}"))
        ).scalar_one_or_none()
        evals[tf] = dict(row.value) if row else None
    active = (
        (
            await session.execute(
                select(Signal).where(Signal.status.in_(ACTIVE)).order_by(Signal.id.desc())
            )
        )
        .scalars()
        .all()
    )
    news_p: NewsParams = await appconfig.load(session, "news")
    bo = blackout(
        now, await load_events(session, now - timedelta(hours=3), now + timedelta(hours=3)), news_p
    )
    mode = await appconfig.get_mode(session, s.operation_mode)
    return {
        "symbol": s.symbol,
        "now": now.isoformat(),
        "mode": mode,
        "provider": s.data_provider,
        "feed": feed,
        "price": {
            "mid": mid,
            "bid": bid,
            "ask": ask,
            "spread": (ask - bid) if ask is not None and bid is not None else None,
            "bid_ask_available": bid is not None,
            "last_update": tick.get("received_at"),
            "kind": tick.get("kind"),
        },
        "change": change,
        "market_open": is_market_open(now),
        "direction": general_direction(snaps),
        "evaluations": evals,
        "active_signals": [signal_dict(x) for x in active],
        "news_blackout": {
            "active": bo.active,
            "reason": bo.reason,
            "ends": bo.ends.isoformat() if bo.ends else None,
        },
    }


# ---------------- segnali e giornale ----------------
@router.get("/signals")
async def list_signals(
    status: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    q = select(Signal).order_by(Signal.id.desc()).limit(limit)
    if status == "active":
        q = q.where(Signal.status.in_(ACTIVE))
    elif status:
        q = q.where(Signal.status == status)
    return {"signals": [signal_dict(x) for x in (await session.execute(q)).scalars()]}


@router.get("/signals/{sid}")
async def get_signal(sid: int, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    x = (await session.execute(select(Signal).where(Signal.id == sid))).scalar_one_or_none()
    if x is None:
        raise HTTPException(404, "segnale non trovato")
    evs = (
        (
            await session.execute(
                select(SignalEvent)
                .where(SignalEvent.signal_id == sid)
                .order_by(SignalEvent.ts, SignalEvent.id)
            )
        )
        .scalars()
        .all()
    )
    return {
        **signal_dict(x),
        "events": [
            {
                "ts": e.ts.isoformat(),
                "type": e.type,
                "price": float(e.price) if e.price is not None else None,
                "lots": float(e.lots),
                "note": e.note,
            }
            for e in evs
        ],
    }


@router.post("/signals/{sid}/cancel")
async def cancel_signal(sid: int, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    x = (await session.execute(select(Signal).where(Signal.id == sid))).scalar_one_or_none()
    if x is None:
        raise HTTPException(404, "segnale non trovato")
    if x.status != "pending":
        raise HTTPException(409, f"si può annullare solo un segnale in attesa (stato: {x.status})")
    now = datetime.now(UTC)
    x.status, x.closed_ts = "cancelled", now
    session.add(
        SignalEvent(
            signal_id=sid, ts=now, type="cancelled", price=None, note="annullato manualmente"
        )
    )
    from davicash.notify import messages as msg

    await enqueue(
        session,
        f"sig:{sid}:cancelled",
        "cancelled",
        msg.event_text(signal_dict(x), "cancelled", None, None, "annullato manualmente"),
        sid,
    )
    await session.commit()
    return {"id": sid, "status": "cancelled"}


@router.get("/journal")
async def journal(
    limit: int = Query(100, ge=1, le=500), session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    rows = (
        (await session.execute(select(Signal).order_by(Signal.id.desc()).limit(limit)))
        .scalars()
        .all()
    )
    out = []
    for x in rows:
        d = signal_dict(x)
        out.append(
            {
                "id": d["id"],
                "created_ts": d["created_ts"],
                "direction": d["direction"],
                "timeframe": d["timeframe"],
                "entry": d["entry"],
                "sl": d["sl"],
                "tps": [d["tp1"], d["tp2"], d["tp3"]],
                "score": d["score"],
                "confirmations": d["explanation"],
                "families": d["families"],
                "status": d["status"],
                "filled": d["filled"],
                "pnl": d["pnl"],
                "r": d["r_multiple"],
                "motivation": " · ".join(d["explanation"]),
                "chart_ref": {
                    "timeframe": d["timeframe"],
                    "until": d["created_ts"],
                    "url": f"/api/analysis/smc/chart?timeframe={d['timeframe']}&until={d['created_ts']}",
                },
                "strategy_version": d["strategy_version"],
                "mode": d["mode"],
            }
        )
    return {"journal": out}


@router.get("/stats")
async def stats(
    days: int = Query(90, ge=1, le=3650),
    timeframe: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(days=days)
    q = select(Signal).where(Signal.created_ts >= since)
    if timeframe:
        q = q.where(Signal.timeframe == timeframe)
    rows = (await session.execute(q)).scalars().all()
    risk = await appconfig.load(session, "risk")
    recs = [
        TradeRec(
            x.timeframe,
            x.direction,
            float(x.pnl or 0),
            float(x.r_multiple or 0),
            x.opened_ts or x.created_ts,
            x.closed_ts or x.created_ts,
            tuple(x.families),
            x.strategy_version,
            float(x.score),
        )
        for x in rows
        if x.filled and x.status.startswith("closed")
    ]
    by_status: dict[str, int] = {}
    for x in rows:
        by_status[x.status] = by_status.get(x.status, 0) + 1
    rep = full_report(recs, risk.capital, FAMILIES)
    eq, curve = risk.capital, []
    for r in sorted(recs, key=lambda t: t.closed):
        eq += r.pnl
        curve.append({"t": r.closed.isoformat(), "equity": eq})
    return {
        "days": days,
        "capital": risk.capital,
        "signals_total": len(rows),
        "by_status": by_status,
        "simulated_trades": len(recs),
        "not_filled": sum(1 for x in rows if not x.filled and x.status in NOT_FILLED_FINAL),
        "open": sum(1 for x in rows if x.status in ACTIVE),
        "report": rep,
        "equity": curve,
        "note": "Risultati di operazioni SIMULATE (paper trading), non garantiscono performance future.",
    }


# ---------------- backtest ----------------
class BacktestReq(BaseModel):
    period: str = Field("30d", description="30d | 90d | 6m | 1y | custom")
    tf: str = "M15"
    start: datetime | None = None
    end: datetime | None = None
    label: str = ""


@router.post("/backtests")
async def start_backtest(
    body: BacktestReq, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    if body.tf not in BACKTEST_TFS:
        raise HTTPException(
            400,
            f"timeframe non supportato per il backtest: {body.tf} (usa {', '.join(BACKTEST_TFS)})",
        )
    try:
        start, end = resolve_period(body.period, body.start, body.end, datetime.now(UTC))
        strat, risk, inst = (
            await appconfig.load(session, "strategy"),
            await appconfig.load(session, "risk"),
            await appconfig.load(session, "instrument"),
        )
        sim, news_p = await appconfig.load(session, "sim"), await appconfig.load(session, "news")
        rid = await create_run(
            session, body.tf, start, end, body.label or f"{body.period} {body.tf}"
        )
        await session.commit()
    except BacktestDataError as exc:
        raise HTTPException(409 if "già in esecuzione" in str(exc) else 400, str(exc)) from exc
    task = asyncio.create_task(
        run_job(
            get_sessionmaker(),
            get_settings().symbol,
            rid,
            body.tf,
            start,
            end,
            strat,
            risk,
            inst,
            sim,
            news_p,
        )
    )
    _bg.add(task)
    task.add_done_callback(_bg.discard)
    return {"id": rid, "status": "running", "start": start.isoformat(), "end": end.isoformat()}


@router.get("/backtests")
async def list_backtests(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (
        (await session.execute(select(BacktestRun).order_by(BacktestRun.id.desc()).limit(30)))
        .scalars()
        .all()
    )
    return {
        "backtests": [
            {
                "id": r.id,
                "status": r.status,
                "tf": r.tf,
                "label": r.label,
                "start": r.start.isoformat(),
                "end": r.end.isoformat(),
                "created_at": r.created_at.isoformat(),
                "error": r.error,
                "overall": (r.report or {}).get("overall") if r.status == "done" else None,
                "decisions": r.decisions if r.status == "done" else None,
            }
            for r in rows
        ]
    }


@router.get("/backtests/{rid}")
async def get_backtest(
    rid: int, trades: bool = False, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    r = (
        await session.execute(select(BacktestRun).where(BacktestRun.id == rid))
    ).scalar_one_or_none()
    if r is None:
        raise HTTPException(404, "backtest non trovato")
    out = {
        "id": r.id,
        "status": r.status,
        "tf": r.tf,
        "label": r.label,
        "start": r.start.isoformat(),
        "end": r.end.isoformat(),
        "error": r.error,
        "report": r.report,
        "coverage": r.coverage,
        "decisions": r.decisions,
        "assumptions": r.assumptions,
        "params": r.params,
        "trades_count": len(r.trades or []),
    }
    if trades:
        out["trades"] = r.trades
    return out


# ---------------- impostazioni ----------------
@router.get("/settings")
async def get_all_settings(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    out: dict[str, Any] = {
        sec: appconfig.to_plain(await appconfig.load(session, sec)) for sec in appconfig.DEFAULTS
    }
    out["notify"] = await appconfig.get_notify(session)
    out["mode"] = await appconfig.get_mode(session, get_settings().operation_mode)
    out["meta"] = {
        "notify_categories": appconfig.NOTIFY_CATEGORIES,
        "modes": ["analysis", "paper", "live"],
        "live_enabled": False,
        "instrument_presets": list(INSTRUMENT_PRESETS),
        "strategy_version": STRATEGY_VERSION,
        "telegram_configured": bool(
            get_settings().telegram_bot_token and get_settings().telegram_chat_id
        ),
    }
    return out


@router.put("/settings/mode")
async def put_mode(
    body: dict[str, Any], session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    try:
        m = await appconfig.set_mode(session, str(body.get("mode", "")))
    except appconfig.ConfigError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"mode": m}


@router.put("/settings/notify")
async def put_notify(
    body: dict[str, Any], session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    try:
        r = await appconfig.save_notify(session, body)
    except appconfig.ConfigError as exc:
        raise _err(exc) from exc
    await session.commit()
    return r


@router.put("/settings/{section}")
async def put_section(
    section: str, body: dict[str, Any], session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    try:
        r = await appconfig.save(session, section, dict(body))
    except appconfig.ConfigError as exc:
        raise _err(exc) from exc
    await session.commit()
    return r


# ---------------- notizie ----------------
@router.get("/news/upcoming")
async def news_upcoming(
    hours: int = Query(72, ge=1, le=336), session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    now = datetime.now(UTC)
    p: NewsParams = await appconfig.load(session, "news")
    events = await load_events(session, now - timedelta(hours=6), now + timedelta(hours=hours))
    bo = blackout(now, events, p)
    return {
        "now": now.isoformat(),
        "events": [e.to_dict() for e in upcoming(now, events, hours)],
        "recent": [e.to_dict() for e in events if e.ts < now][-10:],
        "blackout": {
            "active": bo.active,
            "reason": bo.reason,
            "starts": bo.starts.isoformat() if bo.starts else None,
            "ends": bo.ends.isoformat() if bo.ends else None,
        },
        "params": appconfig.to_plain(p),
        "source_note": "Calendario ForexFactory (feed pubblico settimanale): orari e valori 'previsto/precedente' dalla fonte; "
        "il valore 'effettivo' NON è fornito. Gli eventi manuali riportano la propria fonte e lo stato (confermato / indiscrezione).",
    }


class ManualNews(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    ts: datetime
    impact: str = "high"
    status: str = "unconfirmed"
    category: str = "geopolitical"
    source: str = "manuale"
    url: str | None = None


@router.post("/news/manual")
async def news_manual(
    body: ManualNews, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    try:
        e = await add_manual(
            session,
            body.title,
            body.ts,
            body.impact,
            body.status,
            body.category,
            "USD",
            body.source,
            body.url,
        )
    except ValueError as exc:
        raise _err(exc) from exc
    await session.commit()
    return e.to_dict()


@router.post("/news/refresh")
async def news_refresh() -> dict[str, Any]:
    prov = FaireEconomyProvider()
    try:
        n = await refresh(get_sessionmaker(), prov)
    finally:
        await prov.aclose()
    return {"saved": n, "ok": n > 0}


# ---------------- notifiche ----------------
@router.get("/notifications")
async def list_notifications(
    limit: int = Query(50, ge=1, le=200), session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    rows = (
        (await session.execute(select(Notification).order_by(Notification.id.desc()).limit(limit)))
        .scalars()
        .all()
    )
    pending = (
        await session.execute(
            select(func.count()).select_from(Notification).where(Notification.status == "pending")
        )
    ).scalar_one()
    return {
        "pending": pending,
        "notifications": [
            {
                "id": n.id,
                "category": n.category,
                "signal_id": n.signal_id,
                "status": n.status,
                "attempts": n.attempts,
                "last_error": n.last_error,
                "created_at": n.created_at.isoformat(),
                "sent_at": n.sent_at.isoformat() if n.sent_at else None,
                "text": n.text,
            }
            for n in rows
        ],
    }


@router.post("/notifications/test")
async def notifications_test() -> dict[str, Any]:
    s = get_settings()
    c = TelegramClient(s.telegram_bot_token, s.telegram_chat_id)
    if not c.configured:
        raise HTTPException(
            400,
            "Telegram non configurato: imposta TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID nell'ambiente del server",
        )
    try:
        mid = await c.send("DAVICASH – messaggio di prova.\nSe lo leggi, le notifiche funzionano.")
    except Exception as exc:
        raise HTTPException(502, f"invio fallito: {exc}") from exc
    finally:
        await c.aclose()
    return {"sent": True, "message_id": mid}


_ = httpx
