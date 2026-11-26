"""Contesto multi-timeframe 'as-of': tutte le letture a un istante usano SOLO dati già chiusi.

Gli eventi dell'analisi sono causali (verificato dai test no-lookahead); le zone hanno stato finale, che
qui viene RICOSTRUITO all'indice voluto con i timestamp di formazione/tocco/chiusura. Quindi lo stesso
contesto serve sia al live sia al backtest senza ricalcolare nulla barra per barra.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from davicash.analysis.engine import analyze
from davicash.analysis.flow.engine import analyze_flow
from davicash.analysis.flow.metrics import volume_available
from davicash.analysis.flow.types import FBar
from davicash.analysis.indicators import atr, ema
from davicash.analysis.smc.engine import analyze_smc
from davicash.analysis.smc.params import SMCParams
from davicash.analysis.smc.swings import find_swings
from davicash.analysis.smc.types import Swing, Zone
from davicash.analysis.types import TAEvent
from davicash.data.timeframes import TF_MINUTES
from davicash.trading.params import StrategyParams

TF_ORDER = ("M1", "M5", "M15", "H1", "H4", "D1")


@dataclass
class TFState:
    tf: str
    bars: list[FBar]
    status: str
    ema: list[float | None] = field(default_factory=list)
    atr: list[float | None] = field(default_factory=list)
    events: list[TAEvent] = field(default_factory=list)
    zones: list[Zone] = field(default_factory=list)
    swings: list[Swing] = field(default_factory=list)
    has_volume: bool = False
    idx: dict[datetime, int] = field(default_factory=dict)
    by_idx: dict[int, list[TAEvent]] = field(default_factory=dict)
    close_ts: list[datetime] = field(default_factory=list)
    trend_arr: list[str | None] = field(default_factory=list)
    zone_idx: dict[tuple[str, str], tuple[list[int], list[Zone]]] = field(default_factory=dict)
    swing_conf: list[int] = field(default_factory=list)

    def closed_index_at(self, t: datetime) -> int:
        """Indice dell'ultima barra CHIUSA entro l'istante t (chiusura = apertura + durata TF)."""
        return bisect_right(self.close_ts, t) - 1

    def recent(self, i: int, lookback: int, kinds: set[str] | list[str]) -> list[TAEvent]:
        ks = set(kinds)
        out: list[TAEvent] = []
        for j in range(max(0, i - lookback + 1), i + 1):
            out.extend(e for e in self.by_idx.get(j, []) if e.kind in ks)
        return out

    def zone_state(self, z: Zone, i: int) -> str | None:
        """Stato della zona alla chiusura della barra i. None se non ancora formata."""
        if self.idx[z.formed_ts] > i:
            return None
        closed = z.closed_ts is not None and self.idx.get(z.closed_ts, 10**9) <= i
        touched = z.first_touch_ts is not None and self.idx.get(z.first_touch_ts, 10**9) <= i
        if z.kind == "fvg":
            return "mitigated" if closed else "partial" if touched else "open"
        if z.kind == "ob":
            return "invalidated" if closed else "mitigated" if touched else "active"
        return "swept" if closed else "active"

    ZONE_MAX_AGE = 300  # barre: zone più vecchie non sono rilevanti per ingressi/target
    SWING_KEEP = 60  # ultimi swing considerati

    def active_zones(
        self, i: int, kind: str, direction: str | None = None
    ) -> list[tuple[Zone, str]]:
        out: list[tuple[Zone, str]] = []
        dirs = [direction] if direction else ["bull", "bear", "neutral"]
        for d in dirs:
            pair = self.zone_idx.get((kind, d))
            if not pair:
                continue
            formed, zs = pair
            lo, hi = bisect_left(formed, i - self.ZONE_MAX_AGE), bisect_right(formed, i)
            for z in zs[lo:hi]:
                st = self.zone_state(z, i)
                if st in ("open", "partial", "active", "mitigated"):
                    out.append((z, st))
        return out

    def trend(self, i: int) -> str | None:
        """Trend SMC alla barra i (ultima rottura confermata non smentita da una rottura falsa)."""
        return self.trend_arr[i] if 0 <= i < len(self.trend_arr) else None

    def swings_asof(self, i: int) -> list[Swing]:
        k = bisect_right(self.swing_conf, i)
        return self.swings[max(0, k - self.SWING_KEEP) : k]


@dataclass
class MarketContext:
    states: dict[str, TFState]

    def get(self, tf: str) -> TFState | None:
        return self.states.get(tf)


def build_state(tf: str, bars: list[FBar], p: StrategyParams) -> TFState:
    n = len(bars)
    st = TFState(tf=tf, bars=bars, status="ok" if n >= p.min_bars else "insufficient_data")
    st.idx = {b.ts: i for i, b in enumerate(bars)}
    dur = timedelta(minutes=TF_MINUTES[tf])
    st.close_ts = [b.ts + dur for b in bars]
    st.has_volume = volume_available(bars)
    if st.status != "ok":
        return st
    plain = [b.as_bar() for b in bars]
    st.ema = ema([b.c for b in bars], 21)
    st.atr = atr(plain, 14)
    ta = analyze(plain, tf)
    smc = analyze_smc(plain, tf)
    flow = analyze_flow(bars, tf)
    st.events = sorted(
        [*ta.events, *smc.events, *flow.events], key=lambda e: (e.ts, e.category, e.kind)
    )
    st.zones = smc.zones
    st.swings = find_swings(plain, SMCParams().swing_n[tf])
    for e in st.events:
        st.by_idx.setdefault(st.idx[e.ts], []).append(e)
    st.swings.sort(key=lambda w: (w.confirmed_at, w.idx))
    st.swing_conf = [w.confirmed_at for w in st.swings]
    groups: dict[tuple[str, str], list[Zone]] = {}
    for z in st.zones:
        groups.setdefault((z.kind, z.direction), []).append(z)
    for key, zs in groups.items():
        zs.sort(key=lambda z: st.idx[z.formed_ts])
        st.zone_idx[key] = ([st.idx[z.formed_ts] for z in zs], zs)
    stack: list[str] = []
    for j in range(n):
        for e in st.by_idx.get(j, []):
            if e.category != "smc":
                continue
            if (
                e.kind.startswith(("bos_", "choch_"))
                and "unconfirmed" not in e.kind
                and "confirmed" not in e.kind
            ):
                stack.append(e.direction)
            elif e.kind.startswith("false_") and stack:
                stack.pop()
        st.trend_arr.append(stack[-1] if stack else None)
    return st


def build_context(
    bars_by_tf: dict[str, list[FBar]], p: StrategyParams, tfs: set[str] | None = None
) -> MarketContext:
    wanted = tfs if tfs is not None else set(bars_by_tf)
    return MarketContext(
        {
            tf: build_state(tf, bars_by_tf[tf], p)
            for tf in TF_ORDER
            if tf in bars_by_tf and tf in wanted
        }
    )
