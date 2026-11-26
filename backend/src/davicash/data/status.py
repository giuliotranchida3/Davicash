"""Stato del feed: connessione, mercato, freschezza dei dati. Funzione pura, testabile."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from enum import StrEnum

from davicash.data.market_hours import is_market_open


class Connection(StrEnum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    UNKNOWN = "unknown"  # nessun tentativo ancora concluso


class Freshness(StrEnum):
    FRESH = "fresh"
    DELAYED = "delayed"
    MARKET_CLOSED = "market_closed"
    NO_DATA = "no_data"


@dataclass(frozen=True, slots=True)
class FeedStatus:
    connection: Connection
    market_open: bool
    freshness: Freshness
    data_age_s: float | None
    consecutive_failures: int
    last_error: str | None

    def as_dict(self) -> dict[str, object]:
        return asdict(self)

    @property
    def tradable_data(self) -> bool:
        """Solo con dati FRESCHI e connessione attiva il motore può emettere segnali."""
        return self.connection is Connection.CONNECTED and self.freshness is Freshness.FRESH


def evaluate(
    *,
    now: datetime,
    last_success_at: datetime | None,
    consecutive_failures: int,
    data_age_s: float | None,
    last_error: str | None,
    fresh_max_age_s: float,
    disconnect_after_failures: int = 3,
) -> FeedStatus:
    market_open = is_market_open(now)
    if consecutive_failures >= disconnect_after_failures:
        conn = Connection.DISCONNECTED
    elif last_success_at is None:
        conn = Connection.UNKNOWN
    else:
        conn = Connection.CONNECTED

    if data_age_s is None:
        fresh = Freshness.MARKET_CLOSED if not market_open else Freshness.NO_DATA
    elif not market_open:
        fresh = Freshness.MARKET_CLOSED
    elif conn is Connection.DISCONNECTED or data_age_s > fresh_max_age_s:
        fresh = Freshness.DELAYED
    else:
        fresh = Freshness.FRESH
    return FeedStatus(conn, market_open, fresh, data_age_s, consecutive_failures, last_error)
