from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from davicash.analysis.types import TAEvent


@dataclass(frozen=True, slots=True)
class Swing:
    idx: int
    kind: str  # high | low
    price: float
    ts: datetime
    confirmed_at: int  # indice della barra alla cui CHIUSURA lo swing diventa noto


@dataclass(slots=True)
class Zone:
    timeframe: str
    kind: str  # fvg | ob | eqh | eql
    direction: str  # bull | bear | neutral
    top: float
    bottom: float
    anchor_ts: datetime  # candela che definisce la zona (FVG: candela centrale; OB: candela OB)
    formed_ts: datetime  # candela alla cui chiusura la zona è nota
    state: str
    fill_pct: float | None = None
    retest_count: int = 0
    first_touch_ts: datetime | None = None
    closed_ts: datetime | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SMCResult:
    timeframe: str
    status: str
    events: list[TAEvent]
    zones: list[Zone]
    snapshot: dict[str, Any]
