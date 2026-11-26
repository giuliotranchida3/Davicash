"""Orari del mercato spot dell'oro (convenzione FX: giorno di trading 17:00-17:00 New York).

Aperto: domenica 17:00 ET -> venerdì 17:00 ET, con pausa giornaliera 17:00-18:00 ET (lun-gio).
LIMITE NOTO: le festività (es. Natale, Capodanno) non sono modellate; in quei casi il sistema
risulterà "mercato aperto, dati in ritardo" finché il provider non riprende a fornire candele.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")


def is_market_open(ts: datetime) -> bool:
    local = ts.astimezone(NY)
    wd, h = local.weekday(), local.hour  # lun=0 .. dom=6
    if wd == 5:
        return False
    if wd == 6:
        return h >= 17
    if wd == 4:
        return h < 17
    return h != 17


def utcnow() -> datetime:
    return datetime.now(UTC)
