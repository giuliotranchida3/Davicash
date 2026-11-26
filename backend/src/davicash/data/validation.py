"""Controlli di qualità sulle candele ricevute: nulla di sospetto entra nel DB in silenzio."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from davicash.data.market_hours import is_market_open
from davicash.data.types import RawCandle

MAX_JUMP = Decimal("0.03")  # >3% in un'unica candela M1 sull'oro = dato sospetto
MINUTE = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class Rejected:
    candle: RawCandle
    reason: str


def validate_candles(
    raw: list[RawCandle], now: datetime, prev_close: Decimal | None = None
) -> tuple[list[RawCandle], list[Rejected]]:
    """Scarta candele incoerenti, future o con salti anomali; elimina i duplicati (vince l'ultima)."""
    by_ts: dict[datetime, RawCandle] = {}
    for c in raw:
        by_ts[c.ts_open] = c
    valid: list[RawCandle] = []
    rejected: list[Rejected] = []
    prev = prev_close
    for ts in sorted(by_ts):
        c = by_ts[ts]
        reason = None
        if min(c.open, c.high, c.low, c.close) <= 0:
            reason = "prezzo non positivo"
        elif c.high < max(c.open, c.close, c.low) or c.low > min(c.open, c.close, c.high):
            reason = "OHLC incoerente"
        elif c.ts_open > now + MINUTE:
            reason = "timestamp nel futuro"
        elif c.ts_open.second != 0 or c.ts_open.microsecond != 0:
            reason = "timestamp non allineato al minuto"
        elif prev is not None and abs(c.open - prev) / prev > MAX_JUMP:
            reason = "salto anomalo rispetto alla chiusura precedente"
        if reason:
            rejected.append(Rejected(c, reason))
            continue
        valid.append(c)
        prev = c.close
    return valid, rejected


def missing_ranges(
    present: set[datetime], start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    """Intervalli [a, b) di minuti con mercato aperto privi di candela M1."""
    ranges: list[tuple[datetime, datetime]] = []
    cur: datetime | None = None
    t = start
    while t < end:
        if is_market_open(t) and t not in present:
            if cur is None:
                cur = t
        elif cur is not None:
            ranges.append((cur, t))
            cur = None
        t += MINUTE
    if cur is not None:
        ranges.append((cur, end))
    return ranges
