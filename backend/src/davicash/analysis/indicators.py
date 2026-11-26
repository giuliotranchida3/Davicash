from __future__ import annotations

from collections.abc import Sequence

from davicash.analysis.types import Bar


def ema(values: Sequence[float], period: int) -> list[float | None]:
    """EMA standard: seme = SMA dei primi `period` valori, poi alpha = 2/(period+1)."""
    out: list[float | None] = [None] * len(values)
    if period < 1 or len(values) < period:
        return out
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    k = 2.0 / (period + 1)
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def true_range(bars: Sequence[Bar]) -> list[float]:
    tr: list[float] = []
    for i, b in enumerate(bars):
        if i == 0:
            tr.append(b.h - b.l)
        else:
            pc = bars[i - 1].c
            tr.append(max(b.h - b.l, abs(b.h - pc), abs(b.l - pc)))
    return tr


def atr(bars: Sequence[Bar], period: int = 14) -> list[float | None]:
    """ATR di Wilder: seme = media dei primi `period` TR, poi (prev*(p-1)+TR)/p."""
    out: list[float | None] = [None] * len(bars)
    if len(bars) < period:
        return out
    tr = true_range(bars)
    prev = sum(tr[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(bars)):
        prev = (prev * (period - 1) + tr[i]) / period
        out[i] = prev
    return out


def ema_distance(
    close: float, ema_value: float, atr_value: float | None
) -> dict[str, float | None]:
    d = close - ema_value
    return {
        "abs": d,
        "pct": d / ema_value * 100 if ema_value else None,
        "atr": d / atr_value if atr_value else None,
    }
