"""Analisi SMC di un timeframe: funzione pura e deterministica."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from davicash.analysis.indicators import atr
from davicash.analysis.smc.fvg import find_fvgs
from davicash.analysis.smc.liquidity import liquidity
from davicash.analysis.smc.orderblocks import find_order_blocks
from davicash.analysis.smc.params import SMCParams
from davicash.analysis.smc.structure import smc_structure
from davicash.analysis.smc.swings import find_swings
from davicash.analysis.smc.types import SMCResult
from davicash.analysis.types import Bar, TAEvent


def merge_same_key(events: list[TAEvent]) -> list[TAEvent]:
    """Garantisce al massimo un evento per (ts, kind): gli altri finiscono in details['also']."""
    groups: dict[tuple[object, str], list[TAEvent]] = defaultdict(list)
    for e in events:
        groups[(e.ts, e.kind)].append(e)
    out: list[TAEvent] = []
    for g in groups.values():
        first = g[0]
        if len(g) > 1:
            first = TAEvent(
                first.timeframe,
                first.ts,
                first.category,
                first.kind,
                first.direction,
                first.price,
                {**first.details, "also": [x.details for x in g[1:]]},
            )
        out.append(first)
    return out


def analyze_smc(
    bars: list[Bar], tf: str, params: SMCParams | None = None, persist_from: int | None = None
) -> SMCResult:
    p = params or SMCParams()
    n = len(bars)
    if n < p.min_bars:
        return SMCResult(
            tf, "insufficient_data", [], [], {"status": "insufficient_data", "bars": n}
        )
    atr_v = atr(bars, p.atr_period)
    swings = find_swings(bars, p.swing_n[tf])
    st_events, breaks, st_snap = smc_structure(bars, atr_v, swings, tf, p)
    fvg_zones, fvg_events = find_fvgs(bars, atr_v, tf, p)
    liq_events, eq_zones = liquidity(bars, atr_v, swings, tf, p)
    ob_zones, ob_events = find_order_blocks(bars, atr_v, breaks, fvg_zones, tf, p)

    idx = {b.ts: i for i, b in enumerate(bars)}
    lo = max(p.min_bars, persist_from if persist_from is not None else p.min_bars)
    events = merge_same_key([*st_events, *fvg_events, *liq_events, *ob_events])
    events = sorted((e for e in events if idx[e.ts] >= lo), key=lambda e: (e.ts, e.kind))
    zones = [z for z in [*fvg_zones, *ob_zones, *eq_zones] if idx[z.formed_ts] >= p.min_bars]

    last = bars[-1].c
    active = [z for z in zones if z.state in ("open", "partial", "active", "mitigated")]
    snap: dict[str, Any] = {
        "status": "ok",
        "bars": n,
        "version": "smc-1",
        **st_snap,
        "zones": {
            k: sum(
                1
                for z in zones
                if z.kind == k and z.state in ("open", "partial", "active", "mitigated")
            )
            for k in ("fvg", "ob", "eqh", "eql")
        },
        "nearest_below": _nearest(active, last, below=True),
        "nearest_above": _nearest(active, last, below=False),
    }
    return SMCResult(tf, "ok", events, zones, snap)


def _nearest(zones: list[Any], price: float, below: bool) -> dict[str, Any] | None:
    cands = [z for z in zones if (z.top <= price if below else z.bottom >= price)]
    if not cands:
        return None
    z = max(cands, key=lambda z: z.top) if below else min(cands, key=lambda z: z.bottom)
    return {
        "kind": z.kind,
        "direction": z.direction,
        "top": z.top,
        "bottom": z.bottom,
        "state": z.state,
    }
