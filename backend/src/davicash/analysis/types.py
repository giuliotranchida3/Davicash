"""Tipi dell'analisi tecnica. Tutto qui è puro (nessun DB, nessuna rete)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True, slots=True)
class Bar:
    ts: datetime  # apertura della candela
    o: float
    h: float
    l: float
    c: float

    @property
    def body(self) -> float:
        return abs(self.c - self.o)

    @property
    def range(self) -> float:
        return self.h - self.l

    @property
    def upper(self) -> float:
        return self.h - max(self.o, self.c)

    @property
    def lower(self) -> float:
        return min(self.o, self.c) - self.l


@dataclass(frozen=True, slots=True)
class TAEvent:
    """Fatto tecnico verificabile, generato alla CHIUSURA della candela `ts`."""

    timeframe: str
    ts: datetime
    category: str  # ema | pattern | structure
    kind: str
    direction: str  # bull | bear | neutral
    price: float  # chiusura della candela che conferma l'evento
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class TFAnalysis:
    timeframe: str
    status: str  # ok | insufficient_data
    events: list[TAEvent]
    snapshot: dict[str, Any]
