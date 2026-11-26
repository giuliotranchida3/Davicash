"""Fair Value Gap (3 candele) con ciclo di vita.

Bullish FVG alla barra i: low[i] > high[i-2]  -> zona [bottom=high[i-2], top=low[i]].
Bearish FVG alla barra i: high[i] < low[i-2]  -> zona [bottom=high[i], top=low[i-2]].
Ampiezza = top - bottom, richiesta >= fvg_min_atr * ATR(i). La zona è nota alla chiusura di i.
Riempimento (barre j > i): penetrazione = top - low[j] (bull) / high[j] - bottom (bear), massimo cumulato.
- open: nessuna penetrazione  - partial: 0 < penetrazione < ampiezza (fill_pct = pen/ampiezza)
- mitigated: penetrazione >= ampiezza (gap completamente colmato, anche solo con l'ombra)
"""

from __future__ import annotations

from davicash.analysis.smc.params import SMCParams
from davicash.analysis.smc.types import Zone
from davicash.analysis.types import Bar, TAEvent


def find_fvgs(
    bars: list[Bar], atr_v: list[float | None], tf: str, p: SMCParams
) -> tuple[list[Zone], list[TAEvent]]:
    zones: list[Zone] = []
    events: list[TAEvent] = []
    n = len(bars)
    for i in range(2, n):
        a = atr_v[i]
        if a is None:
            continue
        first, last = bars[i - 2], bars[i]
        if last.l > first.h:
            d, bottom, top = "bull", first.h, last.l
        elif last.h < first.l:
            d, bottom, top = "bear", last.h, first.l
        else:
            continue
        size = top - bottom
        if size < p.fvg_min_atr * a:
            continue
        z = Zone(
            tf,
            "fvg",
            d,
            top,
            bottom,
            bars[i - 1].ts,
            bars[i].ts,
            "open",
            0.0,
            details={"size": size, "size_atr": size / a},
        )
        base = {"top": top, "bottom": bottom, "size": size, "anchor_ts": z.anchor_ts.isoformat()}
        events.append(
            TAEvent(tf, bars[i].ts, "smc", f"fvg_{d}", d, bars[i].c, {**base, "size_atr": size / a})
        )
        max_pen = 0.0
        for j in range(i + 1, n):
            pen = top - bars[j].l if d == "bull" else bars[j].h - bottom
            if pen <= 0:
                continue
            max_pen = max(max_pen, pen)
            z.fill_pct = min(max_pen / size, 1.0)
            if max_pen >= size:
                z.state, z.closed_ts = "mitigated", bars[j].ts
                if z.first_touch_ts is None:
                    z.first_touch_ts = bars[j].ts
                events.append(
                    TAEvent(tf, bars[j].ts, "smc", f"fvg_mitigated_{d}", d, bars[j].c, base)
                )
                break
            if z.state == "open":
                z.state, z.first_touch_ts = "partial", bars[j].ts
                events.append(
                    TAEvent(
                        tf,
                        bars[j].ts,
                        "smc",
                        f"fvg_partial_{d}",
                        d,
                        bars[j].c,
                        {**base, "fill_pct": z.fill_pct},
                    )
                )
        zones.append(z)
    return zones, events
