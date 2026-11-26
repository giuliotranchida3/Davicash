"""Volume Profile, POC, Value Area, HVN, LVN.

STIMA: ogni barra distribuisce il proprio peso in modo uniforme sul range [low, high] (non sono
disponibili i prezzi delle singole transazioni). Peso = volume TICK se disponibile ('tick_volume_estimate'),
altrimenti 1 per barra ('time_at_price': tempo trascorso a quel prezzo, nessun volume).
- POC: bin con peso massimo (parità: il più basso).
- Value Area: espansione a coppie di bin dal POC finché si copre il 70% del peso (VAL/VAH = estremi).
- Profilo smussato s[k] = (v[k-1] + 2 v[k] + v[k+1]) / 4 per HVN/LVN.
- HVN: massimo locale di s con s >= media + 0.5 sigma.
- LVN: tra due HVN consecutivi, il bin minimo se s <= 0.6 x il più basso dei due HVN.
"""

from __future__ import annotations

import itertools
from typing import Any

from davicash.analysis.flow.metrics import volume_available
from davicash.analysis.flow.params import FlowParams
from davicash.analysis.flow.types import FBar


def volume_profile(bars: list[FBar], p: FlowParams | None = None) -> dict[str, Any] | None:
    p = p or FlowParams()
    if not bars:
        return None
    use_vol = volume_available(bars)
    lo, hi = min(b.l for b in bars), max(b.h for b in bars)
    if hi <= lo:
        return None
    nb = p.profile_bins
    step = (hi - lo) / nb
    vals = [0.0] * nb
    for b in bars:
        w = b.v if use_vol else 1.0
        if w <= 0:
            continue
        i0 = min(nb - 1, int((b.l - lo) / step))
        if b.h <= b.l:
            vals[i0] += w
            continue
        i1 = min(nb - 1, int((b.h - lo) / step))
        for k in range(i0, i1 + 1):
            seg = min(b.h, lo + (k + 1) * step) - max(b.l, lo + k * step)
            if seg > 0:
                vals[k] += w * seg / (b.h - b.l)
    total = sum(vals)
    if total <= 0:
        return None
    poc = max(range(nb), key=lambda k: (vals[k], -k))
    a = b_ = poc
    acc = vals[poc]
    while acc < p.value_area * total and (a > 0 or b_ < nb - 1):
        up = sum(vals[b_ + 1 : b_ + 3]) if b_ < nb - 1 else -1.0
        dn = sum(vals[max(0, a - 2) : a]) if a > 0 else -1.0
        if up >= dn:
            acc += up
            b_ = min(nb - 1, b_ + 2)
        else:
            acc += dn
            a = max(0, a - 2)
    s = [(vals[max(0, k - 1)] + 2 * vals[k] + vals[min(nb - 1, k + 1)]) / 4 for k in range(nb)]
    mean = sum(s) / nb
    sd = (sum((x - mean) ** 2 for x in s) / nb) ** 0.5
    hvn = [
        k
        for k in range(nb)
        if s[k] >= (s[k - 1] if k else -1)
        and s[k] > (s[k + 1] if k < nb - 1 else -1)
        and s[k] >= mean + p.hvn_sigma * sd
    ]
    lvn: list[int] = []
    for h1, h2 in itertools.pairwise(hvn):
        if h2 - h1 < 2:
            continue
        m = min(range(h1 + 1, h2), key=lambda k: (s[k], k))
        if s[m] <= p.lvn_ratio * min(s[h1], s[h2]):
            lvn.append(m)

    def node(k: int) -> dict[str, float]:
        return {
            "low": lo + k * step,
            "high": lo + (k + 1) * step,
            "price": lo + (k + 0.5) * step,
            "value": vals[k],
            "share": vals[k] / total,
        }

    return {
        "basis": "tick_volume_estimate" if use_vol else "time_at_price",
        "volume_kind": "tick_volume" if use_vol else "none",
        "bars": len(bars),
        "bin_size": step,
        "low": lo,
        "high": hi,
        "total": total,
        "bins": [node(k) for k in range(nb)],
        "poc": node(poc),
        "val": lo + a * step,
        "vah": lo + (b_ + 1) * step,
        "hvn": [node(k) for k in hvn],
        "lvn": [node(k) for k in lvn],
        "quality": {
            "profile": "estimate",
            "poc_hvn_lvn": "interpretation",
            "distribution_inside_bar": "assumption_uniform",
        },
    }
