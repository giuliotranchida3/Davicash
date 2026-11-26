"""Swing (fractal) con disuguaglianze STRETTE: massimi/minimi uguali ai vicini non sono swing.

Swing high alla barra p: high[p] > high delle n barre a sinistra e delle n a destra.
Noto solo alla chiusura della barra p+n (`confirmed_at`): nessun lookahead se usato per indice.
"""

from __future__ import annotations

from davicash.analysis.smc.types import Swing
from davicash.analysis.types import Bar


def find_swings(bars: list[Bar], n: int) -> list[Swing]:
    out: list[Swing] = []
    for p in range(n, len(bars) - n):
        h, lo = bars[p].h, bars[p].l
        if h > max(b.h for b in bars[p - n : p]) and h > max(b.h for b in bars[p + 1 : p + n + 1]):
            out.append(Swing(p, "high", h, bars[p].ts, p + n))
        if lo < min(b.l for b in bars[p - n : p]) and lo < min(
            b.l for b in bars[p + 1 : p + n + 1]
        ):
            out.append(Swing(p, "low", lo, bars[p].ts, p + n))
    out.sort(key=lambda s: (s.confirmed_at, s.idx, s.kind))
    return out


def by_confirmation(swings: list[Swing]) -> dict[int, list[Swing]]:
    d: dict[int, list[Swing]] = {}
    for s in swings:
        d.setdefault(s.confirmed_at, []).append(s)
    return d
