"""Livelli di liquidità HTF: PDH/PDL (giorno precedente), PWH/PWL (settimana precedente), Midnight Open.

Modulo puro. Giornata di trading = rollover 17:00 New York; settimana di trading = da domenica 17:00 NY a venerdì 17:00.
Usa SOLO barre già chiuse all'istante `t` (nessun lookahead). Un livello è «consumato» quando il prezzo l'ha già superato
nel periodo corrente (la liquidità è stata presa): ha ancora valore informativo ma non è più un obiettivo.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

from davicash.analysis.flow.types import FBar
from davicash.analysis.spread import trading_day

NY = ZoneInfo("America/New_York")


@lru_cache(maxsize=500_000)
def _trading_day(ts: datetime) -> str:
    return trading_day(ts)


@lru_cache(maxsize=500_000)
def trading_week(ts: datetime) -> str:
    """Settimana di trading: la domenica 17:00 NY appartiene già alla settimana che inizia."""
    d = (ts.astimezone(NY) + timedelta(hours=7)).date()
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def _hl(bars: list[FBar], key: Any) -> dict[str, tuple[float, float, datetime, datetime]]:
    """per periodo: (massimo, minimo, ts del massimo, ts del minimo)"""
    out: dict[str, list[Any]] = {}
    for b in bars:
        k = key(b.ts)
        if k not in out:
            out[k] = [b.h, b.l, b.ts, b.ts]
        else:
            o = out[k]
            if b.h > o[0]:
                o[0], o[2] = b.h, b.ts
            if b.l < o[1]:
                o[1], o[3] = b.l, b.ts
    return {k: (v[0], v[1], v[2], v[3]) for k, v in out.items()}


def _first_beyond(
    bars: list[FBar], period: str, key: Any, level: float, above: bool
) -> datetime | None:
    for b in bars:
        if key(b.ts) == period and (b.h > level if above else b.l < level):
            return b.ts
    return None


def htf_levels(
    bars: list[FBar], price: float, atr: float | None, midnight_open: float | None = None
) -> dict[str, Any]:
    """Livelli HTF dalle barre chiuse (M15 consigliate). `price` = ultimo prezzo; `atr` per la distanza in ATR."""
    out: dict[str, Any] = {"available": False, "levels": [], "reason": None}
    if not bars:
        out["reason"] = "nessuna candela disponibile"
        return out
    days, weeks = _hl(bars, _trading_day), _hl(bars, trading_week)
    cur_d, cur_w = _trading_day(bars[-1].ts), trading_week(bars[-1].ts)
    prev_d = max((k for k in days if k < cur_d), default=None)
    prev_w = max((k for k in weeks if k < cur_w), default=None)
    levels: list[dict[str, Any]] = []

    def add(
        key: str, name: str, value: float, period: str, kind: str, above: bool, keyf: Any
    ) -> None:
        # consumato: nel periodo corrente il prezzo ha già superato il livello (liquidità presa)
        cur = days[cur_d] if keyf is _trading_day else weeks[cur_w]
        hit = cur[0] > value if above else cur[1] < value
        when = (
            _first_beyond(bars, cur_d if keyf is _trading_day else cur_w, keyf, value, above)
            if hit
            else None
        )
        d = price - value
        levels.append(
            {
                "key": key,
                "name": name,
                "kind": kind,
                "price": value,
                "period": period,
                "distance": round(d, 5),
                "distance_atr": round(d / atr, 3) if atr else None,
                "side": "sotto il prezzo" if d >= 0 else "sopra il prezzo",
                "consumed": hit,
                "consumed_ts": when.isoformat() if when else None,
                "status": "consumata (superata nel periodo corrente)" if hit else "intatta",
            }
        )

    if prev_d:
        add("PDH", "Previous Day High", days[prev_d][0], prev_d, "high", True, _trading_day)
        add("PDL", "Previous Day Low", days[prev_d][1], prev_d, "low", False, _trading_day)
    if prev_w:
        add("PWH", "Previous Week High", weeks[prev_w][0], prev_w, "high", True, trading_week)
        add("PWL", "Previous Week Low", weeks[prev_w][1], prev_w, "low", False, trading_week)
    out["levels"] = levels
    out["available"] = bool(levels)
    out["midnight_open"] = None
    if midnight_open is not None:
        d = price - midnight_open
        out["midnight_open"] = {
            "price": midnight_open,
            "distance": round(d, 5),
            "distance_atr": round(d / atr, 3) if atr else None,
            "side": "sotto il prezzo" if d >= 0 else "sopra il prezzo",
        }
    if not levels:
        out["reason"] = "storico insufficiente: serve almeno un giorno di trading precedente"
    out["day"], out["week"] = cur_d, cur_w
    return out


def target_side_levels(view: dict[str, Any], bull: bool) -> list[dict[str, Any]]:
    """Livelli nella direzione del trade: per un BUY sono i massimi (PDH/PWH), per un SELL i minimi (PDL/PWL)."""
    want = "high" if bull else "low"
    return [lv for lv in view.get("levels", []) if lv["kind"] == want]


def midnight_open_price(bars: list[FBar], t: datetime) -> float | None:
    """Prezzo di apertura delle 00:00 New York del giorno (NY) di `t`; None se non ci sono dati vicini a quell'ora."""
    from datetime import UTC, time

    mid = datetime.combine(t.astimezone(NY).date(), time(0), NY).astimezone(UTC)
    for b in bars:
        if b.ts >= mid:
            return b.o if b.ts - mid <= timedelta(minutes=30) and b.ts <= t else None
    return None
