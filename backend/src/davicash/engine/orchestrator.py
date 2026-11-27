"""Orchestrazione dell'engine: valutazione segnali, ciclo di vita, invio notifiche, monitoraggio, notizie."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import func, select

from davicash.api.system import resources
from davicash.core import appconfig
from davicash.core.config import Settings
from davicash.core.db import get_sessionmaker
from davicash.data import repository as repo
from davicash.data.macro import refresh as macro_refresh
from davicash.data.market_hours import is_market_open
from davicash.data.twelvedata import TwelveDataProvider
from davicash.models import Candle
from davicash.news.service import FaireEconomyProvider, compute_reactions, refresh
from davicash.notify.scanner import connection_check, scan
from davicash.notify.telegram import TelegramClient, flush
from davicash.trading.service import TradingService

log = structlog.get_logger()


def assert_mode_safe(s: Settings) -> None:
    """Il trading reale NON esiste. Qualsiasi tentativo di attivarlo ferma l'avvio."""
    if s.operation_mode not in ("analysis", "paper"):
        raise SystemExit(
            f"OPERATION_MODE={s.operation_mode!r} non ammesso: LIVE TRADING non è implementato (usa 'analysis' o 'paper')"
        )


class _Cats(dict[str, bool]):
    def get_or_true(self, c: str) -> bool:
        return self.get(c, True)


async def trading_loop(s: Settings) -> None:
    sm = get_sessionmaker()
    svc = TradingService(sm, s.symbol, s.operation_mode)
    seen: dict[str, datetime | None] = {}
    while True:
        try:
            now = datetime.now(UTC)
            async with sm() as session:
                strat = await appconfig.load(session, "strategy")
                mode = await appconfig.get_mode(session, s.operation_mode)
                fresh = False
                for tf in strat.signal_tfs:
                    last = (
                        await session.execute(
                            select(func.max(Candle.ts_open)).where(
                                Candle.symbol == s.symbol, Candle.timeframe == tf
                            )
                        )
                    ).scalar_one()
                    if last is not None and seen.get(tf) != last:
                        seen[tf] = last
                        fresh = True
            if fresh:
                await svc.evaluate(now)
            if mode == "paper":
                await svc.update_lifecycle(now)
        except Exception:
            log.exception("trading_loop_error")
        await asyncio.sleep(s.trading_eval_interval_s)


async def notifier_loop(s: Settings) -> None:
    sm = get_sessionmaker()
    svc = TradingService(sm, s.symbol, s.operation_mode)
    client = TelegramClient(s.telegram_bot_token, s.telegram_chat_id)
    if not client.configured:
        log.warning(
            "telegram_not_configured",
            hint="imposta TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID: le notifiche restano in coda",
        )
    try:
        while True:
            try:
                async with sm() as session:
                    cats = _Cats(await appconfig.get_notify(session))
                await flush(sm, client, cats.get_or_true, svc.still_valid)
            except Exception:
                log.exception("notifier_loop_error")
            await asyncio.sleep(10)
    finally:
        await client.aclose()


async def monitor_loop(s: Settings) -> None:
    sm = get_sessionmaker()
    while True:
        try:
            now = datetime.now(UTC)
            await scan(sm, s.symbol, now)
            await connection_check(sm, now, is_market_open(now))
            async with sm() as session:
                detail: dict[str, Any] = {
                    "resources": resources(),
                    "mode": await appconfig.get_mode(session, s.operation_mode),
                }
                await repo.set_heartbeat(session, "monitor", "ok", detail)
                await session.commit()
        except Exception:
            log.exception("monitor_loop_error")
        await asyncio.sleep(60)


async def macro_loop(s: Settings) -> None:
    """DXY/US10Y per il Radar. Non configurato = stato dichiarato, nessun dato finto."""
    sm = get_sessionmaker()
    if s.macro_provider == "none" or not s.twelvedata_api_key:
        async with sm() as session:
            await repo.set_heartbeat(
                session,
                "macro",
                "not_configured",
                {
                    "provider": s.macro_provider,
                    "reason": "MACRO_PROVIDER=none o chiave mancante: DXY/US10Y in attesa di collegamento",
                },
            )
            await session.commit()
        log.warning(
            "macro_not_configured", hint="imposta MACRO_PROVIDER=twelvedata e TWELVEDATA_API_KEY"
        )
        return
    provs: dict[str, TwelveDataProvider] = {
        sym: TwelveDataProvider(s.twelvedata_api_key, sym)
        for sym in (s.macro_dxy_symbol, s.macro_us10y_symbol)
    }
    try:
        while True:
            try:
                await macro_refresh(sm, provs, s.macro_provider, datetime.now(UTC))  # type: ignore[arg-type]
            except Exception:
                log.exception("macro_loop_error")
            await asyncio.sleep(s.macro_poll_interval_s)
    finally:
        for p in provs.values():
            await p._client.aclose()


async def news_loop(s: Settings) -> None:
    sm = get_sessionmaker()
    prov = FaireEconomyProvider()
    try:
        while True:
            try:
                n = await refresh(sm, prov)
                r = await compute_reactions(sm, s.symbol, datetime.now(UTC))
                log.info("news_refreshed", events=n, reactions=r)
                async with sm() as session:
                    await repo.set_heartbeat(
                        session,
                        "news",
                        "ok",
                        {
                            "events": n,
                            "at": datetime.now(UTC).isoformat(),
                            "source": "forexfactory (faireconomy)",
                        },
                    )
                    await session.commit()
            except Exception as exc:
                log.exception("news_loop_error")
                async with sm() as session:
                    await repo.set_heartbeat(
                        session,
                        "news",
                        "error",
                        {
                            "error": f"{type(exc).__name__}: {exc}"[:200],
                            "at": datetime.now(UTC).isoformat(),
                        },
                    )
                    await session.commit()
            await asyncio.sleep(3600)
    finally:
        await prov.aclose()
