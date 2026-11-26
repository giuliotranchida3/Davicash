"""Struttura di mercato: swing (fractal), HH/HL/LH/LL, trend, consolidamento, BOS, inversione.

- Swing high alla barra p: high[p] > high delle n barre a sinistra E > high delle n barre a destra
  (disuguaglianze STRETTE: massimi uguali non formano swing). Confermato alla chiusura della barra p+n.
- Etichetta rispetto allo swing precedente dello stesso tipo: HH/LH/EH (uguale), HL/LL/EL.
- Trend: uptrend = ultimo swing high HH e ultimo swing low HL; downtrend = LH e LL;
  altrimenti consolidation (anche con swing contrastanti o uguali). 'undefined' finché mancano 2+2 swing.
- Rottura a CHIUSURA dell'ultimo swing high/low non ancora rotto:
  * contro il trend (rompe il massimo in downtrend / il minimo in uptrend) => `reversal` (stato reversal_*)
  * altrimenti => `bos` (break of structure).
Ogni livello viene rotto una sola volta. Eventi alla barra i dipendono solo dalle barre <= i.
"""

from __future__ import annotations

from typing import Any

from davicash.analysis.types import Bar, TAEvent


def _label(new: float, prev: float | None, up: str, down: str, eq: str) -> str:
    if prev is None:
        return "first"
    return up if new > prev else down if new < prev else eq


def structure_events(bars: list[Bar], tf: str, n: int) -> tuple[list[TAEvent], dict[str, Any]]:
    events: list[TAEvent] = []
    highs: list[dict[str, Any]] = []
    lows: list[dict[str, Any]] = []
    trend = "undefined"
    key_high: float | None = None
    key_low: float | None = None

    def emit(i: int, kind: str, direction: str, **d: Any) -> None:
        events.append(TAEvent(tf, bars[i].ts, "structure", kind, direction, bars[i].c, d))

    def set_trend(i: int, new: str) -> None:
        nonlocal trend
        if new != trend:
            emit(
                i,
                "trend_change",
                {
                    "uptrend": "bull",
                    "reversal_bull": "bull",
                    "downtrend": "bear",
                    "reversal_bear": "bear",
                }.get(new, "neutral"),
                **{"from": trend, "to": new},
            )
            trend = new

    for i in range(len(bars)):
        p = i - n
        new_swing = False
        if p >= n:
            h, lo = bars[p].h, bars[p].l
            if h > max(b.h for b in bars[p - n : p]) and h > max(b.h for b in bars[p + 1 : i + 1]):
                lab = _label(h, highs[-1]["price"] if highs else None, "HH", "LH", "EH")
                highs.append({"price": h, "ts": bars[p].ts.isoformat(), "label": lab})
                key_high, new_swing = h, True
                if lab != "first":
                    emit(
                        i,
                        lab,
                        {"HH": "bull", "LH": "bear"}.get(lab, "neutral"),
                        swing_ts=bars[p].ts.isoformat(),
                        swing_price=h,
                        prev_price=highs[-2]["price"],
                    )
            if lo < min(b.l for b in bars[p - n : p]) and lo < min(
                b.l for b in bars[p + 1 : i + 1]
            ):
                lab = _label(lo, lows[-1]["price"] if lows else None, "HL", "LL", "EL")
                lows.append({"price": lo, "ts": bars[p].ts.isoformat(), "label": lab})
                key_low, new_swing = lo, True
                if lab != "first":
                    emit(
                        i,
                        lab,
                        {"HL": "bull", "LL": "bear"}.get(lab, "neutral"),
                        swing_ts=bars[p].ts.isoformat(),
                        swing_price=lo,
                        prev_price=lows[-2]["price"],
                    )
        if new_swing and len(highs) >= 2 and len(lows) >= 2:
            lh, ll = highs[-1]["label"], lows[-1]["label"]
            set_trend(
                i,
                "uptrend"
                if (lh, ll) == ("HH", "HL")
                else "downtrend"
                if (lh, ll) == ("LH", "LL")
                else "consolidation",
            )

        c = bars[i].c
        if key_high is not None and c > key_high:
            if trend == "downtrend":
                emit(i, "reversal", "bull", broken_level=key_high)
                set_trend(i, "reversal_bull")
            else:
                emit(i, "bos", "bull", broken_level=key_high)
            key_high = None
        if key_low is not None and c < key_low:
            if trend == "uptrend":
                emit(i, "reversal", "bear", broken_level=key_low)
                set_trend(i, "reversal_bear")
            else:
                emit(i, "bos", "bear", broken_level=key_low)
            key_low = None

    snap = {
        "trend": trend,
        "swing_highs": highs[-3:],
        "swing_lows": lows[-3:],
        "key_high": key_high,
        "key_low": key_low,
    }
    return events, snap
