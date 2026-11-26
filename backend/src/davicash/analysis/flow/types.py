from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from davicash.analysis.types import Bar, TAEvent


@dataclass(frozen=True, slots=True)
class FBar:
    """Candela con volume. v = volume TICK del provider (spot/CFD), 0 se il provider non lo fornisce."""

    ts: datetime
    o: float
    h: float
    l: float
    c: float
    v: float = 0.0

    def as_bar(self) -> Bar:
        return Bar(self.ts, self.o, self.h, self.l, self.c)


@dataclass(slots=True)
class FlowResult:
    timeframe: str
    status: str
    events: list[TAEvent]
    snapshot: dict[str, Any] = field(default_factory=dict)
