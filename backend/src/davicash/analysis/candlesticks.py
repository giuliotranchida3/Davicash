"""Pattern a candele giapponesi con regole numeriche esplicite (vedi PatternParams).

Notazione: range = h-l, body = |c-o|, upper/lower = ombre. ATR = ATR(14) alla barra corrente.
Contesto = movimento delle chiusure nelle `context_bars` barre PRIMA del pattern, misurato in ATR.
- doji: body <= 10% range, range >= 0.3 ATR.
- hammer: contesto ribassista; lower >= 2*body; upper <= 10% range; body >= 5% range; range >= 0.5 ATR.
- shooting_star: contesto rialzista; upper >= 2*body; lower <= 10% range; idem.
- bullish_engulfing: barra precedente ribassista, corrente rialzista, corpo corrente >= 0.3 ATR e
  > corpo precedente, open <= close prec. e close >= open prec.; contesto ribassista. Bearish speculare.
- morning_star: B1 ribassista con corpo >= 60% range e >= 0.5 ATR; B2 con corpo <= 30% del corpo di B1 e
  max(o,c) <= close di B1; B3 rialzista con corpo >= 0.4 ATR e close > punto medio del corpo di B1;
  contesto ribassista prima di B1. evening_star speculare.
"""

from __future__ import annotations

from davicash.analysis.params import PatternParams
from davicash.analysis.types import Bar, TAEvent


def _context(bars: list[Bar], start: int, a: float, p: PatternParams) -> int:
    """-1 trend ribassista, +1 rialzista, 0 neutro, prima della barra `start`."""
    j = start - 1
    if j - p.context_bars < 0:
        return 0
    mv = bars[j].c - bars[j - p.context_bars].c
    return -1 if mv <= -p.context_min_atr * a else 1 if mv >= p.context_min_atr * a else 0


def patterns_at(
    bars: list[Bar], i: int, a: float | None, tf: str, p: PatternParams
) -> list[TAEvent]:
    if a is None or a <= 0:
        return []
    b = bars[i]
    out: list[TAEvent] = []

    def ev(kind: str, direction: str, **d: float) -> None:
        out.append(TAEvent(tf, b.ts, "pattern", kind, direction, b.c, {"atr": a, **d}))

    rng, body = b.range, b.body
    if rng <= 0:
        return out

    if body <= p.doji_body_ratio * rng and rng >= p.doji_min_range_atr * a:
        ev("doji", "neutral", body_ratio=body / rng, range_atr=rng / a)

    if rng >= p.min_range_atr * a and body >= p.min_body_range * rng:
        ctx = _context(bars, i, a, p)
        if (
            ctx == -1
            and b.lower >= p.shadow_body_mult * body
            and b.upper <= p.opposite_shadow_max * rng
        ):
            ev("hammer", "bull", lower_to_body=b.lower / body, range_atr=rng / a)
        if (
            ctx == 1
            and b.upper >= p.shadow_body_mult * body
            and b.lower <= p.opposite_shadow_max * rng
        ):
            ev("shooting_star", "bear", upper_to_body=b.upper / body, range_atr=rng / a)

    if i >= 1:
        q = bars[i - 1]
        ctx = _context(bars, i - 1, a, p)
        big = b.body >= p.engulf_min_body_atr * a and b.body > q.body
        if big and ctx == -1 and q.c < q.o and b.c > b.o and b.o <= q.c and b.c >= q.o:
            ev("bullish_engulfing", "bull", body_ratio=b.body / q.body, body_atr=b.body / a)
        if big and ctx == 1 and q.c > q.o and b.c < b.o and b.o >= q.c and b.c <= q.o:
            ev("bearish_engulfing", "bear", body_ratio=b.body / q.body, body_atr=b.body / a)

    if i >= 2:
        f, m = bars[i - 2], bars[i - 1]
        ctx = _context(bars, i - 2, a, p)
        f_big = (
            f.range > 0
            and f.body >= p.star_first_body_range * f.range
            and f.body >= p.star_first_body_atr * a
        )
        m_small = m.body <= p.star_middle_body_max * f.body
        l_big = b.body >= p.star_last_body_atr * a
        mid = (f.o + f.c) / 2
        if (
            f_big
            and m_small
            and l_big
            and ctx == -1
            and f.c < f.o
            and max(m.o, m.c) <= f.c
            and b.c > b.o
            and b.c > mid
        ):
            ev("morning_star", "bull", first_body_atr=f.body / a, close_vs_mid=b.c - mid)
        if (
            f_big
            and m_small
            and l_big
            and ctx == 1
            and f.c > f.o
            and min(m.o, m.c) >= f.c
            and b.c < b.o
            and b.c < mid
        ):
            ev("evening_star", "bear", first_body_atr=f.body / a, close_vs_mid=mid - b.c)
    return out


def pattern_events(
    bars: list[Bar], atr_v: list[float | None], tf: str, p: PatternParams
) -> list[TAEvent]:
    out: list[TAEvent] = []
    for i in range(len(bars)):
        out.extend(patterns_at(bars, i, atr_v[i], tf, p))
    return out
