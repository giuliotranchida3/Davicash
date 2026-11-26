"""Metriche di flusso di base. Tutto ciò che deriva dalla posizione della chiusura è una STIMA."""

from __future__ import annotations

from collections.abc import Sequence

from davicash.analysis.flow.types import FBar


def volume_available(bars: Sequence[FBar], min_fraction: float = 0.9) -> bool:
    """True solo se il provider fornisce davvero volume (almeno il 90% delle barre con v > 0)."""
    if not bars:
        return False
    return sum(1 for b in bars if b.v > 0) >= min_fraction * len(bars)


def clv(b: FBar) -> float | None:
    """Close Location Value in [-1, +1]: (2c - h - l) / (h - l). None se il range è nullo."""
    r = b.h - b.l
    return None if r <= 0 else (2 * b.c - b.h - b.l) / r


def buy_pct(b: FBar) -> float | None:
    """STIMA della quota 'compratrice' della barra: posizione della chiusura nel range, 0-100."""
    r = b.h - b.l
    return None if r <= 0 else 100.0 * (b.c - b.l) / r


def est_delta(b: FBar) -> float | None:
    """STIMA del volume delta = volume * CLV. Richiede volume; non è un delta reale (nessun dato bid/ask)."""
    c = clv(b)
    return None if c is None or b.v <= 0 else b.v * c


def median(xs: Sequence[float]) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def robust_z(v: float, window: Sequence[float]) -> float | None:
    """z robusto = (v - mediana) / (1.4826 * MAD) sulle barre PRECEDENTI. None se MAD = 0."""
    if not window:
        return None
    med = median(window)
    mad = median([abs(x - med) for x in window])
    return None if mad == 0 else (v - med) / (1.4826 * mad)


def cvd(bars: Sequence[FBar]) -> list[float | None]:
    """Cumulative Volume Delta STIMATO, ancorato alla prima barra della finestra. None senza volume."""
    if not volume_available(bars):
        return [None] * len(bars)
    out: list[float | None] = []
    acc = 0.0
    for b in bars:
        acc += est_delta(b) or 0.0
        out.append(acc)
    return out
