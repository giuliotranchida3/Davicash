"""Tipi comuni del livello dati. Indipendenti da qualunque provider."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

TIMEFRAMES = ("M1", "M5", "M15", "H1", "H4", "D1")


@dataclass(frozen=True, slots=True)
class RawCandle:
    """Candela OHLC. `complete=None` = il provider non dice se è chiusa."""

    ts_open: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int = 0
    complete: bool | None = None


@dataclass(frozen=True, slots=True)
class Quote:
    """Prezzo bid/ask reale con il timestamp del provider."""

    ts: datetime
    bid: Decimal
    ask: Decimal

    @property
    def mid(self) -> Decimal:
        return (self.bid + self.ask) / 2


class ProviderError(Exception):
    """Errore generico del provider (rete, 5xx, risposta non valida)."""


class ProviderAuthError(ProviderError):
    """Credenziali mancanti o rifiutate (401/403)."""


class ProviderRateLimited(ProviderError):
    def __init__(self, message: str = "rate limited", retry_after: float = 60.0) -> None:
        super().__init__(message)
        self.retry_after = retry_after
