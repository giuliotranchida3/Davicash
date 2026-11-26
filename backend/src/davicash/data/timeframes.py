"""Bucket dei timeframe e aggregazione M1 -> M5/M15/H1/H4/D1.

M5/M15/H1 sono allineati all'ora UTC. H4 e D1 sono ancorati alle 17:00 New York
(inizio del giorno di trading FX). Nei giorni di cambio ora legale l'ultimo bucket H4
è accorciato/allungato per terminare esattamente a fine sessione.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import ceil
from zoneinfo import ZoneInfo

from davicash.data.market_hours import is_market_open
from davicash.data.types import RawCandle

NY = ZoneInfo("America/New_York")
TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "H1": 60, "H4": 240, "D1": 1440}
HIGHER = ("M5", "M15", "H1", "H4", "D1")
MINUTE = timedelta(minutes=1)
COMPLETE_RATIO = 0.95


def session_origin(ts: datetime) -> datetime:
    local = ts.astimezone(NY)
    d = local.date() if local.hour >= 17 else local.date() - timedelta(days=1)
    return datetime(d.year, d.month, d.day, 17, tzinfo=NY).astimezone(UTC)


def bucket_bounds(ts: datetime, tf: str) -> tuple[datetime, datetime]:
    ts = ts.astimezone(UTC)
    if tf in ("M1", "M5", "M15", "H1"):
        step = TF_MINUTES[tf] * 60
        e = int(ts.timestamp())
        start = datetime.fromtimestamp(e - e % step, UTC)
        return start, start + timedelta(seconds=step)
    origin = session_origin(ts)
    nxt = session_origin(origin + timedelta(hours=26))
    if tf == "D1":
        return origin, nxt
    if tf == "H4":
        start = origin + (ts - origin) // timedelta(hours=4) * timedelta(hours=4)
        return start, min(start + timedelta(hours=4), nxt)
    raise ValueError(f"timeframe non supportato: {tf}")


@dataclass(frozen=True, slots=True)
class AggCandle:
    timeframe: str
    ts_open: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    n_source: int
    n_expected: int
    complete: bool


def aggregate_all(
    m1: list[RawCandle], now: datetime, timeframes: tuple[str, ...] = HIGHER
) -> list[AggCandle]:
    """Aggrega le M1 in candele dei timeframe superiori. Restituisce SOLO bucket già chiusi."""
    if not m1:
        return []
    m1 = sorted(m1, key=lambda c: c.ts_open)
    lo = bucket_bounds(m1[0].ts_open, "D1")[0]
    hi = bucket_bounds(m1[-1].ts_open, "D1")[1]
    n = int((hi - lo) / MINUTE)
    prefix = [0] * (n + 1)  # prefix[i] = minuti di mercato aperto in [lo, lo+i min)
    for i in range(n):
        prefix[i + 1] = prefix[i] + (1 if is_market_open(lo + i * MINUTE) else 0)

    out: list[AggCandle] = []
    for tf in timeframes:
        groups: dict[datetime, tuple[datetime, list[RawCandle]]] = {}
        for c in m1:
            s, e = bucket_bounds(c.ts_open, tf)
            groups.setdefault(s, (e, []))[1].append(c)
        for s, (e, cs) in groups.items():
            if e > now:
                continue  # bucket ancora in formazione
            expected = prefix[int((e - lo) / MINUTE)] - prefix[int((s - lo) / MINUTE)]
            out.append(
                AggCandle(
                    timeframe=tf,
                    ts_open=s,
                    open=cs[0].open,
                    high=max(c.high for c in cs),
                    low=min(c.low for c in cs),
                    close=cs[-1].close,
                    volume=sum(c.volume for c in cs),
                    n_source=len(cs),
                    n_expected=expected,
                    complete=len(cs) >= ceil(COMPLETE_RATIO * expected),
                )
            )
    return out
