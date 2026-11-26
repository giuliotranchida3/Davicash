"""Client Telegram + coda di notifiche (outbox).

Sicurezza: token e chat id arrivano SOLO da variabili d'ambiente (mai nel codice, mai nei log, mai in repr).
Affidabilità: ogni notifica viene prima salvata (outbox) con dedupe_key unica, poi inviata con retry e backoff;
dopo un riavvio le notifiche in sospeso riprendono. Prima dell'invio di un segnale si verifica che sia ancora valido.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.models import Notification

log = structlog.get_logger()
MAX_ATTEMPTS = 6
STALE_AFTER = {"new_signal_buy": 1800, "new_signal_sell": 1800, "approaching": 900}  # secondi
VALIDITY_CATEGORIES = {"new_signal_buy", "new_signal_sell", "approaching"}


class TelegramError(Exception):
    def __init__(
        self, message: str, retryable: bool = True, retry_after: float | None = None
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after


class TelegramClient:
    def __init__(self, token: str, chat_id: str, client: httpx.AsyncClient | None = None) -> None:
        self._token, self._chat = token, chat_id
        self._client = client or httpx.AsyncClient(base_url="https://api.telegram.org", timeout=20)

    def __repr__(self) -> str:  # mai il token nei log
        return f"TelegramClient(configured={self.configured})"

    @property
    def configured(self) -> bool:
        return bool(self._token and self._chat)

    async def send(self, text: str) -> str:
        if not self.configured:
            raise TelegramError(
                "Telegram non configurato (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID)", retryable=False
            )
        try:
            r = await self._client.post(
                f"/bot{self._token}/sendMessage",
                json={"chat_id": self._chat, "text": text[:4000], "disable_web_page_preview": True},
            )
        except httpx.HTTPError as exc:  # NON includere str(exc): può contenere l'URL col token
            raise TelegramError(f"errore di rete ({type(exc).__name__})") from exc
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code == 200 and body.get("ok"):
            return str(body["result"]["message_id"])
        desc = str(body.get("description", ""))[:120].replace(self._token, "***")
        if r.status_code == 429:
            raise TelegramError(
                "limite di richieste Telegram",
                True,
                float(body.get("parameters", {}).get("retry_after", 30)),
            )
        if r.status_code in (400, 401, 403, 404):
            raise TelegramError(
                f"Telegram ha rifiutato la richiesta (HTTP {r.status_code}): {desc}",
                retryable=False,
            )
        raise TelegramError(f"errore Telegram (HTTP {r.status_code})")

    async def aclose(self) -> None:
        await self._client.aclose()


async def enqueue(
    session: AsyncSession, dedupe_key: str, category: str, text: str, signal_id: int | None = None
) -> bool:
    """Accoda una notifica. False se esiste già (stessa dedupe_key): nessun duplicato, anche dopo un riavvio."""
    stmt = insert(Notification).values(
        dedupe_key=dedupe_key, category=category, signal_id=signal_id, text=text[:4000]
    )
    res = await session.execute(
        stmt.on_conflict_do_nothing(index_elements=["dedupe_key"]).returning(Notification.id)
    )
    return res.scalar_one_or_none() is not None


async def flush(
    sm: async_sessionmaker[AsyncSession],
    client: TelegramClient,
    enabled: Callable[[str], bool],
    still_valid: Callable[[int | None, str], Awaitable[bool]],
    now: datetime | None = None,
    batch: int = 20,
) -> dict[str, int]:
    now = now or datetime.now(UTC)
    out = {"sent": 0, "skipped": 0, "retry": 0, "failed": 0, "pending_unconfigured": 0}
    async with sm() as s:
        rows = (
            (
                await s.execute(
                    select(Notification)
                    .where(Notification.status == "pending", Notification.next_attempt_at <= now)
                    .order_by(Notification.id)
                    .limit(batch)
                )
            )
            .scalars()
            .all()
        )
        items: list[tuple[int, str, int | None, str, datetime, int]] = [
            (n.id, n.category, n.signal_id, n.text, n.created_at, n.attempts) for n in rows
        ]
    for nid, cat, sig, text, created, attempts in items:
        status: str | None = None
        err: str | None = None
        ext: str | None = None
        nxt: datetime | None = None
        if not enabled(cat):
            status, err = "skipped", "categoria disattivata"
        elif cat in STALE_AFTER and (now - created).total_seconds() > STALE_AFTER[cat]:
            status, err = "skipped", "notifica obsoleta"
        elif cat in VALIDITY_CATEGORIES and not await still_valid(sig, cat):
            status, err = "skipped", "segnale non più valido"
        elif not client.configured:
            out["pending_unconfigured"] += 1
            continue
        else:
            try:
                ext = await client.send(text)
                status = "sent"
            except TelegramError as exc:
                err = str(exc)[:290]
                if not exc.retryable or attempts + 1 >= MAX_ATTEMPTS:
                    status = "failed"
                else:
                    status = "pending"
                    wait = exc.retry_after if exc.retry_after else min(300.0, 5 * 2**attempts)
                    nxt = now + timedelta(seconds=wait)
        async with sm() as s:
            vals: dict[str, Any] = {
                "status": status,
                "attempts": attempts + (0 if status == "skipped" else 1),
                "last_error": err,
            }
            if status == "sent":
                vals.update(sent_at=now, external_id=ext)
            if nxt:
                vals["next_attempt_at"] = nxt
            await s.execute(update(Notification).where(Notification.id == nid).values(**vals))
            await s.commit()
        key = {"sent": "sent", "skipped": "skipped", "failed": "failed", "pending": "retry"}[
            status or "failed"
        ]
        out[key] += 1
        if status == "failed":
            log.warning("telegram_failed", notification=nid, error=err)
    return out
