"""Analisi di un timeframe: EMA 21 + pattern + struttura. Funzione pura e deterministica."""

from __future__ import annotations

from davicash.analysis.candlesticks import pattern_events
from davicash.analysis.ema_signals import ema_events
from davicash.analysis.indicators import atr, ema, ema_distance
from davicash.analysis.params import TAParams
from davicash.analysis.structure import structure_events
from davicash.analysis.types import Bar, TAEvent, TFAnalysis


def analyze(
    bars: list[Bar], tf: str, params: TAParams | None = None, persist_from: int | None = None
) -> TFAnalysis:
    """`persist_from`: indice minimo (nelle `bars`) delle barre di cui restituire gli eventi."""
    p = params or TAParams()
    n = len(bars)
    base = {"bars": n, "min_bars": p.min_bars, "params": p.to_dict()}
    if n < p.min_bars:
        return TFAnalysis(
            tf,
            "insufficient_data",
            [],
            {
                "status": "insufficient_data",
                **base,
                "last_bar_ts": bars[-1].ts.isoformat() if bars else None,
            },
        )

    closes = [b.c for b in bars]
    ema_v = ema(closes, p.ema.period)
    atr_v = atr(bars, p.ema.atr_period)
    st_events, st_snap = structure_events(bars, tf, p.structure.swing_n[tf])
    events: list[TAEvent] = (
        ema_events(bars, ema_v, atr_v, tf, p.ema)
        + pattern_events(bars, atr_v, tf, p.patterns)
        + st_events
    )
    idx = {b.ts: i for i, b in enumerate(bars)}
    lo = max(p.min_bars, persist_from if persist_from is not None else p.min_bars)
    events = sorted(
        (e for e in events if idx[e.ts] >= lo), key=lambda e: (e.ts, e.category, e.kind)
    )

    last = bars[-1]
    e_last, a_last = ema_v[-1], atr_v[-1]
    assert e_last is not None
    slope = None if ema_v[-2] is None else e_last - ema_v[-2]
    snapshot = {
        "status": "ok",
        **base,
        "last_bar_ts": last.ts.isoformat(),
        "close": last.c,
        "ema21": e_last,
        "ema21_slope": slope,
        "side": "above" if last.c > e_last else "below" if last.c < e_last else "on",
        "distance": ema_distance(last.c, e_last, a_last),
        "atr14": a_last,
        **st_snap,
        "recent_events": [
            {
                "ts": e.ts.isoformat(),
                "category": e.category,
                "kind": e.kind,
                "direction": e.direction,
            }
            for e in sorted(events, key=lambda e: e.ts)[-8:]
        ],
    }
    return TFAnalysis(tf, "ok", events, snapshot)
