"""Liquidità: Equal Highs/Lows e sweep con rientro.

Pool = swing high (buy-side) o swing low (sell-side) non ancora superato.
- Equal Highs: nuovo swing high S con |S - L| <= eq_tol_atr*ATR rispetto al livello L di un pool precedente,
  distanti >= eq_min_gap e <= eq_lookback barre, e senza che tra i due nessuna barra abbia superato max(S, L).
  Il pool diventa un cluster con livello = max (Equal Lows: min). Evento `equal_highs/lows` alla conferma di S.
- Sweep (`sweep_high`): high[i] > livello del pool (la liquidità viene catturata); il pool si consuma.
  `sweep_low`: low[i] < livello. Più pool presi nella stessa barra danno un solo evento.
- Rientro (`sweep_reclaim_high`): entro reclaim_bars barre dallo sweep (stessa barra inclusa) una chiusura <= il
  livello più basso preso (sweep dei minimi: >= il più alto). Se non rientra, è una rottura vera, non un rientro.
"""

from __future__ import annotations

from typing import Any

from davicash.analysis.smc.params import SMCParams
from davicash.analysis.smc.swings import by_confirmation
from davicash.analysis.smc.types import Swing, Zone
from davicash.analysis.types import Bar, TAEvent


def liquidity(
    bars: list[Bar], atr_v: list[float | None], swings: list[Swing], tf: str, p: SMCParams
) -> tuple[list[TAEvent], list[Zone]]:
    conf = by_confirmation(swings)
    events: list[TAEvent] = []
    zones: list[Zone] = []
    pools: dict[str, list[dict[str, Any]]] = {"high": [], "low": []}
    pending: list[dict[str, Any]] = []

    def emit(i: int, kind: str, direction: str, **d: Any) -> None:
        events.append(TAEvent(tf, bars[i].ts, "smc", kind, direction, bars[i].c, d))

    for i in range(len(bars)):
        a = atr_v[i]
        for s in conf.get(i, []):
            side = s.kind
            pool: dict[str, Any] = {"level": s.price, "members": [s], "zone": None}
            tol = p.eq_tol_atr * a if a else None
            if tol is not None:
                for q in reversed(pools[side]):
                    last = q["members"][-1]
                    if s.idx - last.idx > p.eq_lookback:
                        break
                    if s.idx - last.idx < p.eq_min_gap or abs(s.price - q["level"]) > tol:
                        continue
                    between = bars[last.idx + 1 : s.idx]
                    if side == "high":
                        top = max(q["level"], s.price)
                        if between and max(b.h for b in between) > top:
                            continue
                        q["level"] = top
                    else:
                        bot = min(q["level"], s.price)
                        if between and min(b.l for b in between) < bot:
                            continue
                        q["level"] = bot
                    q["members"].append(s)
                    pools[side].remove(q)
                    pool = q
                    z = pool["zone"]
                    if z is None:
                        z = Zone(
                            tf,
                            "eqh" if side == "high" else "eql",
                            "bear" if side == "high" else "bull",
                            pool["level"],
                            pool["level"],
                            pool["members"][0].ts,
                            bars[i].ts,
                            "active",
                        )
                        pool["zone"] = z
                        zones.append(z)
                    z.top = z.bottom = pool["level"]
                    z.details = {
                        "count": len(pool["members"]),
                        "members": [m.ts.isoformat() for m in pool["members"]],
                    }
                    emit(
                        i,
                        "equal_highs" if side == "high" else "equal_lows",
                        "bear" if side == "high" else "bull",
                        level=pool["level"],
                        count=len(pool["members"]),
                        tolerance=tol,
                        members=[m.ts.isoformat() for m in pool["members"]],
                    )
                    break
            pools[side].append(pool)
            if len(pools[side]) > p.max_pools:
                pools[side].pop(0)

        for side in ("high", "low"):
            bar = bars[i]
            taken = [
                q
                for q in pools[side]
                if (bar.h > q["level"] if side == "high" else bar.l < q["level"])
            ]
            if not taken:
                continue
            for q in taken:
                pools[side].remove(q)
                if q["zone"] is not None:
                    q["zone"].state, q["zone"].closed_ts = "swept", bar.ts
            lv = [q["level"] for q in taken]
            reclaim_level = min(lv) if side == "high" else max(lv)
            extreme = bar.h if side == "high" else bar.l
            emit(
                i,
                f"sweep_{side}",
                "bear" if side == "high" else "bull",
                level=max(lv) if side == "high" else min(lv),
                level_min=min(lv),
                level_max=max(lv),
                extreme=extreme,
                wick_beyond=abs(extreme - (max(lv) if side == "high" else min(lv))),
                pools=[
                    {
                        "level": q["level"],
                        "kind": "equal" if q["zone"] is not None else "swing",
                        "ts": q["members"][0].ts.isoformat(),
                    }
                    for q in taken
                ],
            )
            pending.append({"side": side, "t": i, "level": reclaim_level, "extreme": extreme})

        for pd in list(pending):
            if i - pd["t"] > p.reclaim_bars:
                pending.remove(pd)
                continue
            bar = bars[i]
            pd["extreme"] = (
                max(pd["extreme"], bar.h) if pd["side"] == "high" else min(pd["extreme"], bar.l)
            )
            ok = bar.c <= pd["level"] if pd["side"] == "high" else bar.c >= pd["level"]
            if ok:
                emit(
                    i,
                    f"sweep_reclaim_{pd['side']}",
                    "bear" if pd["side"] == "high" else "bull",
                    level=pd["level"],
                    extreme=pd["extreme"],
                    bars_to_reclaim=i - pd["t"],
                    sweep_ts=bars[pd["t"]].ts.isoformat(),
                )
                pending.remove(pd)
    return events, zones
