"""Sessioni di mercato, Killzone, overlap e aperture (modulo puro: nessun DB, nessuna rete).

COSA SONO: fasce orarie CONVENZIONALI nei fusi dei rispettivi mercati. NON sono flussi di ordini né dati
istituzionali: dicono *quando* operano di solito certi mercati, non *cosa* fanno.

Orari (ora locale del mercato; l'ora legale è gestita da `zoneinfo`, mai a mano):
- TOKYO / ASIA   09:00-18:00 Asia/Tokyo        (Killzone 09:00-11:00; apertura mercato giapponese 09:00)
- LONDRA         08:00-17:00 Europe/London     (Killzone 08:00-11:00; apertura mercato europeo 08:00, LSE)
- NEW YORK       08:00-17:00 America/New_York  (Killzone 08:00-11:00; apertura mercato americano 09:30, NYSE)
- OVERLAP Londra/New York: intersezione degli intervalli UTC reali (la sua durata varia nelle settimane in cui
  USA e Regno Unito cambiano ora in date diverse).
- MIDNIGHT OPEN: prezzo di apertura delle 00:00 New York.
- APERTURA GIORNALIERA: prezzo di apertura delle 17:00 New York (rollover, lo stesso usato per le candele D1).
- APERTURA SETTIMANALE: prezzo di apertura della domenica 17:00 New York (riapertura del mercato).
Le Killzone sono definite come le prime ore di ogni sessione (punto di partenza ragionato, NON validato:
vanno verificate con il backtest). Sessioni solo nei giorni feriali locali (lun-ven).

Massimo/minimo/range di una sessione sono OSSERVATI dalle candele reali; con dati mancanti il campo è None
e `coverage` dice quanta parte della sessione è coperta; una sessione in corso è marcata `active` (parziale).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
WEEKDAYS_IT = ("Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom")

Bar = tuple[datetime, float, float, float, float]  # (apertura UTC, open, high, low, close)


@dataclass(frozen=True)
class SessionDef:
    key: str
    name: str
    tz: str
    start: time
    end: time
    kz_start: time
    kz_end: time
    market_open: time
    market_open_label: str
    color: str  # r,g,b per la grafica


SESSIONS: tuple[SessionDef, ...] = (
    SessionDef(
        "tokyo",
        "TOKYO / ASIA",
        "Asia/Tokyo",
        time(9),
        time(18),
        time(9),
        time(11),
        time(9),
        "Apertura Tokyo (TSE)",
        "59,130,246",
    ),
    SessionDef(
        "london",
        "LONDRA",
        "Europe/London",
        time(8),
        time(17),
        time(8),
        time(11),
        time(8),
        "Apertura mercato europeo (LSE)",
        "212,175,55",
    ),
    SessionDef(
        "newyork",
        "NEW YORK",
        "America/New_York",
        time(8),
        time(17),
        time(8),
        time(11),
        time(9, 30),
        "Apertura mercato americano (NYSE)",
        "34,197,94",
    ),
)
BY_KEY = {s.key: s for s in SESSIONS}


def _at(d: date, t: time, tz: ZoneInfo) -> datetime:
    """Istante UTC dell'ora locale `t` del giorno `d` nel fuso `tz` (ora legale inclusa)."""
    return datetime.combine(d, t, tzinfo=tz).astimezone(UTC)


def _label(ts: datetime, tz: ZoneInfo) -> str:
    loc = ts.astimezone(tz)
    return f"{loc:%H:%M} {loc:%Z}"


def _day_range(t0: datetime, t1: datetime, tz: ZoneInfo) -> list[date]:
    d = (t0.astimezone(tz) - timedelta(days=1)).date()
    last = (t1.astimezone(tz) + timedelta(days=1)).date()
    out = []
    while d <= last:
        out.append(d)
        d += timedelta(days=1)
    return out


def _bars_in(bars: list[Bar], a: datetime, b: datetime) -> list[Bar]:
    return [x for x in bars if a <= x[0] < b]


def _stats(
    bars: list[Bar], a: datetime, b: datetime, res_min: int, now: datetime
) -> dict[str, Any]:
    inside = _bars_in(bars, a, b)
    expected = max(1, int((b - a).total_seconds() // 60 // res_min))
    status = "upcoming" if now < a else "active" if now < b else "closed"
    cov = round(min(1.0, len(inside) / expected), 3)
    if not inside:
        return {
            "high": None,
            "low": None,
            "range": None,
            "open": None,
            "bars": 0,
            "coverage": 0.0,
            "status": status,
        }
    hi, lo = max(x[2] for x in inside), min(x[3] for x in inside)
    return {
        "high": hi,
        "low": lo,
        "range": round(hi - lo, 5),
        "open": inside[0][1],
        "close": inside[-1][4],
        "bars": len(inside),
        "coverage": cov,
        "status": status,
    }


def _first_open(
    bars: list[Bar], t: datetime, tolerance: timedelta
) -> tuple[datetime, float] | None:
    for x in bars:
        if x[0] >= t:
            return (x[0], x[1]) if x[0] - t <= tolerance else None
    return None


def build_sessions(
    bars: list[Bar], now: datetime, t_from: datetime, t_to: datetime, res_min: int
) -> dict[str, Any]:
    """Sessioni, Killzone, overlap, aperture e statistiche nell'intervallo [t_from, t_to].

    `bars`: candele reali ordinate (risoluzione `res_min` minuti). Nessun valore è inventato:
    senza candele nell'intervallo i prezzi sono None."""
    bars = sorted(bars, key=lambda x: x[0])
    sessions: list[dict[str, Any]] = []
    kzs: list[dict[str, Any]] = []
    marks: list[dict[str, Any]] = []
    for sd in SESSIONS:
        tz = ZoneInfo(sd.tz)
        for d in _day_range(t_from, t_to, tz):
            if d.weekday() >= 5:
                continue
            a, b = _at(d, sd.start, tz), _at(d, sd.end, tz)
            if b < t_from or a > t_to:
                continue
            sessions.append(
                {
                    "key": sd.key,
                    "name": sd.name,
                    "start": a.isoformat(),
                    "end": b.isoformat(),
                    "weekday": WEEKDAYS_IT[d.weekday()],
                    "local_date": d.isoformat(),
                    "start_local": _label(a, tz),
                    "end_local": _label(b, tz),
                    "color": sd.color,
                    **_stats(bars, a, b, res_min, now),
                }
            )
            ka, kb = _at(d, sd.kz_start, tz), _at(d, sd.kz_end, tz)
            kzs.append(
                {
                    "key": sd.key,
                    "name": f"{sd.name} Killzone",
                    "start": ka.isoformat(),
                    "end": kb.isoformat(),
                    "start_local": _label(ka, tz),
                    "end_local": _label(kb, tz),
                    "weekday": WEEKDAYS_IT[d.weekday()],
                    "status": "upcoming" if now < ka else "active" if now < kb else "closed",
                }
            )
            mo = _at(d, sd.market_open, tz)
            if t_from <= mo <= t_to:
                marks.append(
                    {
                        "key": sd.key,
                        "label": sd.market_open_label,
                        "ts": mo.isoformat(),
                        "local": _label(mo, tz),
                        "weekday": WEEKDAYS_IT[d.weekday()],
                    }
                )
    # overlap Londra / New York: intersezione reale degli intervalli UTC
    overlaps: list[dict[str, Any]] = []
    lon = {s["local_date"]: s for s in sessions if s["key"] == "london"}
    for ny in (s for s in sessions if s["key"] == "newyork"):
        for lo in lon.values():
            a = max(datetime.fromisoformat(lo["start"]), datetime.fromisoformat(ny["start"]))
            b = min(datetime.fromisoformat(lo["end"]), datetime.fromisoformat(ny["end"]))
            if a < b and lo["local_date"] == ny["local_date"]:
                overlaps.append(
                    {
                        "name": "OVERLAP Londra/New York",
                        "start": a.isoformat(),
                        "end": b.isoformat(),
                        "minutes": int((b - a).total_seconds() // 60),
                        "weekday": ny["weekday"],
                        "status": "upcoming" if now < a else "active" if now < b else "closed",
                    }
                )
    # aperture: midnight (00:00 NY), giornaliera (17:00 NY), settimanale (domenica 17:00 NY)
    opens: dict[str, list[dict[str, Any]]] = {"midnight": [], "daily": [], "weekly": []}
    for d in _day_range(t_from, t_to, NY):
        for kind, tt, tol, ok in (
            ("midnight", time(0), timedelta(minutes=30), d.weekday() < 5),
            ("daily", time(17), timedelta(hours=1), d.weekday() in (6, 0, 1, 2, 3)),
            ("weekly", time(17), timedelta(hours=3), d.weekday() == 6),
        ):
            t = _at(d, tt, NY)
            if not ok or not (t_from <= t <= t_to):
                continue
            hit = _first_open(bars, t, tol)
            opens[kind].append(
                {
                    "ts": t.isoformat(),
                    "local": _label(t, NY),
                    "weekday": WEEKDAYS_IT[d.weekday()],
                    "price": hit[1] if hit else None,
                    "first_bar": hit[0].isoformat() if hit else None,
                    "reached": None,
                }
            )
    # stato di raggiungimento del Midnight Open: il prezzo successivo l'ha già attraversato?
    for o in opens["midnight"]:
        if o["price"] is None:
            continue
        after = [x for x in bars if x[0] > datetime.fromisoformat(o["ts"])]
        o["reached"] = bool(after) and min(x[3] for x in after) <= o["price"] <= max(
            x[2] for x in after
        )
    active = [s["key"] for s in sessions if s["status"] == "active"]
    kz_active = [k["name"] for k in kzs if k["status"] == "active"]
    return {
        "resolution_min": res_min,
        "from": t_from.isoformat(),
        "to": t_to.isoformat(),
        "now": now.isoformat(),
        "sessions": sorted(sessions, key=lambda s: s["start"]),
        "killzones": sorted(kzs, key=lambda s: s["start"]),
        "overlaps": sorted(overlaps, key=lambda s: s["start"]),
        "market_opens": sorted(marks, key=lambda s: s["ts"]),
        "opens": opens,
        "active_sessions": active,
        "active_killzones": kz_active,
        "overlap_active": any(o["status"] == "active" for o in overlaps),
        "definitions": {
            s.key: {
                "name": s.name,
                "tz": s.tz,
                "session": f"{s.start:%H:%M}-{s.end:%H:%M}",
                "killzone": f"{s.kz_start:%H:%M}-{s.kz_end:%H:%M}",
                "market_open": f"{s.market_open:%H:%M}",
            }
            for s in SESSIONS
        },
        "note": (
            "Fasce orarie convenzionali nei fusi dei mercati (ora legale automatica): non sono flussi "
            "di ordini né dati sui grandi operatori. Massimo/minimo/range sono osservati dalle candele."
        ),
    }


def session_label(ts: datetime) -> str:
    """Sessione di un istante: tokyo | london | newyork | overlap (Londra+New York) | off (nessuna)."""
    active = []
    for sd in SESSIONS:
        tz = ZoneInfo(sd.tz)
        loc = ts.astimezone(tz)
        if loc.weekday() < 5 and sd.start <= loc.time() < sd.end:
            active.append(sd.key)
    if "london" in active and "newyork" in active:
        return "overlap"
    return active[0] if active else "off"


def killzone_state(ts: datetime, enabled: dict[str, bool], post_minutes: int) -> dict[str, Any]:
    """Sessioni e Killzone attive a `ts` (solo quelle abilitate) e minuti dalla fine dell'ultima Killzone."""
    act, kz, last_end = [], [], None
    for sd in SESSIONS:
        if not enabled.get(sd.key, True):
            continue
        tz = ZoneInfo(sd.tz)
        for d in _day_range(ts - timedelta(days=1), ts, tz):
            if d.weekday() >= 5:
                continue
            a, b = _at(d, sd.start, tz), _at(d, sd.end, tz)
            if a <= ts < b:
                act.append(sd.key)
            ka, kb = _at(d, sd.kz_start, tz), _at(d, sd.kz_end, tz)
            if ka <= ts < kb:
                kz.append(sd.key)
            if kb <= ts and (last_end is None or kb > last_end):
                last_end = kb
    mins = int((ts - last_end).total_seconds() // 60) if last_end else None
    return {
        "active": sorted(set(act)),
        "killzone_active": sorted(set(kz)),
        "minutes_since_killzone_end": mins,
        "post_killzone": (not kz) and mins is not None and mins <= post_minutes,
    }
