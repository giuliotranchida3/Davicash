"""Helper per i test di analisi tecnica. Le barre qui sono SINTETICHE e costruite per verificare
la logica: non rappresentano prezzi di mercato."""

import itertools
from datetime import UTC, datetime, timedelta

from davicash.analysis.types import Bar

T0 = datetime(2026, 1, 13, 0, 0, tzinfo=UTC)


def ts(i: int, step_min: int = 15) -> datetime:
    return T0 + timedelta(minutes=step_min * i)


def bar(i: int, o: float, h: float, l: float, c: float) -> Bar:
    return Bar(ts(i), o, h, l, c)


def from_closes(closes: list[float], half: float = 0.1, start: int = 0) -> list[Bar]:
    return [bar(start + k, c, c + half, c - half, c) for k, c in enumerate(closes)]


def path(waypoints: list[float], step: float = 1.0) -> list[float]:
    """Chiusure che vanno linearmente da un waypoint al successivo con passo `step`."""
    out = [waypoints[0]]
    for a, b in itertools.pairwise(waypoints):
        n = round(abs(b - a) / step)
        out += [a + (b - a) * k / n for k in range(1, n + 1)]
    return out


def mirror(bars: list[Bar], axis: float = 100.0) -> list[Bar]:
    return [Bar(b.ts, 2 * axis - b.o, 2 * axis - b.l, 2 * axis - b.h, 2 * axis - b.c) for b in bars]


def kinds(events, category=None):
    return [(e.kind) for e in events if category is None or e.category == category]


def candles(
    closes: list[float], spikes: dict | None = None, wick: float = 0.2, start: int = 0
) -> list[Bar]:
    """Candele con open = chiusura precedente e ombre fisse `wick`; `spikes` {i: (extra_alto, extra_basso)}
    allunga le ombre sulle barre di svolta (altrimenti i massimi uguali non formano swing stretti)."""
    spikes = spikes or {}
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        eh, el = spikes.get(i, (0.0, 0.0))
        out.append(bar(start + i, prev, max(prev, c) + wick + eh, min(prev, c) - wick - el, c))
        prev = c
    return out
