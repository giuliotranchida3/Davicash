"""Order Block: ultima candela opposta prima dell'impulso che produce un BOS/CHoCH confermato.

Per ogni rottura confermata rialzista alla barra b (BOS o CHoCH):
 1. origine dell'impulso = indice del minimo piu' basso in [b-ob_lookback, b] (a parita': il piu' vecchio);
 2. OB = prima candela RIBASSISTA (close<open) cercando da quell'indice a ritroso fino a ob_search_back barre;
 3. valido solo se close[b] - low(OB) >= ob_min_impulse_atr * ATR(b);
 4. zona = [low(OB), high(OB)] (prezzi precisi; corpo in details). Rottura ribassista: speculare.
Ciclo di vita (barre j > b):
 - retest: la barra entra nella zona (bull: low <= top) dopo almeno una barra fuori -> `ob_retest_*`, retest_count+1,
   stato 'mitigated' (zona di mitigazione toccata ma ancora valida)
 - invalidata: chiusura oltre il lato distale (bull: close < bottom; bear: close > top) -> `ob_invalidated_*`
 Un OB e' unico per (direzione, candela): se piu' rotture lo individuano si tiene la prima.
Nota: la formazione dipende solo dalle barre <= b (nessun lookahead).
"""

from __future__ import annotations

from typing import Any

from davicash.analysis.smc.params import SMCParams
from davicash.analysis.smc.types import Zone
from davicash.analysis.types import Bar, TAEvent


def find_order_blocks(
    bars: list[Bar],
    atr_v: list[float | None],
    breaks: list[dict[str, Any]],
    fvgs: list[Zone],
    tf: str,
    p: SMCParams,
) -> tuple[list[Zone], list[TAEvent]]:
    zones: list[Zone] = []
    events: list[TAEvent] = []
    seen: set[tuple[str, int]] = set()
    ts_idx = {b.ts: i for i, b in enumerate(bars)}
    n = len(bars)
    for br in breaks:
        b, d, a = br["idx"], br["dir"], atr_v[br["idx"]]
        if a is None or a <= 0:
            continue
        lo_i = max(0, b - p.ob_lookback)
        window = range(lo_i, b + 1)
        origin = (
            min(window, key=lambda k: (bars[k].l, k))
            if d == "bull"
            else min(window, key=lambda k: (-bars[k].h, k))
        )
        k = None
        for cand in range(origin, max(-1, origin - p.ob_search_back - 1), -1):
            bc = bars[cand]
            if (d == "bull" and bc.c < bc.o) or (d == "bear" and bc.c > bc.o):
                k = cand
                break
        if k is None or (d, k) in seen:
            continue
        ob = bars[k]
        impulse = (bars[b].c - ob.l) if d == "bull" else (ob.h - bars[b].c)
        if impulse < p.ob_min_impulse_atr * a:
            continue
        seen.add((d, k))
        has_fvg = any(z.direction == d and k < ts_idx[z.formed_ts] <= b for z in fvgs)
        z = Zone(
            tf,
            "ob",
            d,
            ob.h,
            ob.l,
            ob.ts,
            bars[b].ts,
            "active",
            None,
            details={
                "body_top": max(ob.o, ob.c),
                "body_bottom": min(ob.o, ob.c),
                "trigger": br["kind"],
                "impulse_atr": impulse / a,
                "has_fvg": has_fvg,
                "level": br["level"],
            },
        )
        base = {
            "top": ob.h,
            "bottom": ob.l,
            "anchor_ts": ob.ts.isoformat(),
            "trigger": br["kind"],
            "impulse_atr": impulse / a,
            "has_fvg": has_fvg,
        }
        events.append(TAEvent(tf, bars[b].ts, "smc", f"ob_{d}", d, bars[b].c, base))
        inside_prev = False
        for j in range(b + 1, n):
            bj = bars[j]
            entered = bj.l <= ob.h if d == "bull" else bj.h >= ob.l
            if entered:
                if not inside_prev:
                    z.retest_count += 1
                    if z.first_touch_ts is None:
                        z.first_touch_ts = bj.ts
                    z.state = "mitigated"
                    events.append(
                        TAEvent(
                            tf,
                            bj.ts,
                            "smc",
                            f"ob_retest_{d}",
                            d,
                            bj.c,
                            {**base, "retest_count": z.retest_count},
                        )
                    )
                inside_prev = True
            else:
                inside_prev = False
            if (d == "bull" and bj.c < ob.l) or (d == "bear" and bj.c > ob.h):
                z.state, z.closed_ts = "invalidated", bj.ts
                events.append(
                    TAEvent(
                        tf,
                        bj.ts,
                        "smc",
                        f"ob_invalidated_{d}",
                        "bear" if d == "bull" else "bull",
                        bj.c,
                        base,
                    )
                )
                break
        zones.append(z)
    return zones, events
