"""Spread XAU/USD da quotazioni Bid/Ask REALI (modulo puro: nessun DB, nessuna rete).

Convenzione di misura (XAU/USD quotato con 2 decimali, es. 2051.23):
- 1 punto = 0.01 USD  (ultima cifra del prezzo)
- 1 pip   = 0.10 USD  (10 punti)
I broker possono usare altre convenzioni: i valori in USD sono sempre mostrati accanto a punti e pip.

Regole (tutte verificabili nei test):
- spread = ask - bid, calcolato SOLO da una coppia bid/ask osservata; mai inventato né fissato a mano;
- quotazioni incoerenti (bid/ask <= 0, ask < bid) sono scartate e contate, non usate;
- baseline = MEDIANA dei campioni della finestra (robusta ai picchi); servono almeno `min_samples` campioni,
  altrimenti lo stato è "learning" (baseline in costruzione) e il valore NON blocca nulla;
- stato: normal (< warn_mult x mediana), elevated (>= warn_mult), critical (>= block_mult);
- allargamento improvviso: stato almeno "elevated" E spread >= 1.5 x lo spread del campione precedente;
- feed non disponibile/dati vecchi: stato "unavailable", `current` = None (il vecchio valore NON è presentato
  come attuale) e l'ultimo valore ricevuto compare solo come `last_known` con il suo orario;
- spread massimo/medio: per "giornata di trading" (rollover alle 17:00 New York), dichiarato nell'output.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

POINT = 0.01  # USD
PIP = 0.10  # USD
NY = ZoneInfo("America/New_York")
WIDENING_VS_PREV = 1.5


def to_points(spread: float) -> float:
    return round(spread / POINT, 2)


def to_pips(spread: float) -> float:
    return round(spread / PIP, 3)


def trading_day(ts: datetime) -> str:
    """Giornata di trading: da 17:00 New York a 17:00 del giorno dopo (gestisce l'ora legale USA)."""
    return (ts.astimezone(NY) + timedelta(hours=7)).date().isoformat()


@dataclass(frozen=True, slots=True)
class MinuteAgg:
    """Aggregato di un minuto, persistito (tabella spread_stats)."""

    minute: datetime
    n: int
    avg: float
    min: float
    max: float
    last_bid: float
    last_ask: float


@dataclass
class _Acc:
    minute: datetime
    n: int = 0
    total: float = 0.0
    lo: float = float("inf")
    hi: float = 0.0
    bid: float = 0.0
    ask: float = 0.0

    def add(self, spread: float, bid: float, ask: float) -> None:
        self.n += 1
        self.total += spread
        self.lo = min(self.lo, spread)
        self.hi = max(self.hi, spread)
        self.bid, self.ask = bid, ask

    def done(self) -> MinuteAgg:
        return MinuteAgg(
            self.minute, self.n, self.total / self.n, self.lo, self.hi, self.bid, self.ask
        )


@dataclass
class SpreadTracker:
    source: str  # nome del provider che fornisce bid/ask (dichiarato in ogni output)
    warn_mult: float = 2.0
    block_mult: float = 3.0
    window_min: int = 30
    min_samples: int = 20
    stale_after_s: float = 120.0
    samples: deque[tuple[datetime, float]] = field(default_factory=deque)
    rejected: int = 0
    _day: str | None = None
    _day_max: float = 0.0
    _day_sum: float = 0.0
    _day_n: int = 0
    _acc: _Acc | None = None
    _closed: list[MinuteAgg] = field(default_factory=list)

    # ------------------------------------------------------------------ input
    def add(self, ts: datetime, bid: float, ask: float) -> bool:
        """Registra una quotazione. False se incoerente (scartata e contata)."""
        if not (bid > 0 and ask > 0 and ask >= bid):
            self.rejected += 1
            return False
        if self.samples and ts <= self.samples[-1][0]:
            return False  # stessa quotazione già vista (il provider non è avanzato)
        spread = round(ask - bid, 5)  # le quotazioni hanno al più 5 decimali: niente rumore float
        self.samples.append((ts, spread))
        cutoff = ts - timedelta(minutes=self.window_min)
        while self.samples and self.samples[0][0] < cutoff:
            self.samples.popleft()
        day = trading_day(ts)
        if day != self._day:
            self._day, self._day_max, self._day_sum, self._day_n = day, 0.0, 0.0, 0
        self._day_max = max(self._day_max, spread)
        self._day_sum += spread
        self._day_n += 1
        minute = ts.astimezone(UTC).replace(second=0, microsecond=0)
        if self._acc is not None and self._acc.minute != minute:
            self._closed.append(self._acc.done())
            self._acc = None
        if self._acc is None:
            self._acc = _Acc(minute)
        self._acc.add(spread, bid, ask)
        return True

    def warm(self, rows: list[MinuteAgg]) -> None:
        """Ripristina la baseline dopo un riavvio dagli aggregati salvati (un campione per minuto).

        Le righe storiche vanno DAVANTI ai campioni vivi e non toccano quelli già ricevuti;
        nessun uso dell'orologio di sistema (il chiamante fornisce solo dati con il loro orario)."""
        first_live = self.samples[0][0] if self.samples else None
        old = [
            (r.minute, r.avg)
            for r in sorted(rows, key=lambda x: x.minute)
            if first_live is None or r.minute < first_live.replace(second=0, microsecond=0)
        ]
        merged = old + list(self.samples)
        if merged:
            cutoff = merged[-1][0] - timedelta(minutes=self.window_min)
            merged = [x for x in merged if x[0] >= cutoff]
        self.samples = deque(merged)

    def pop_closed_minutes(self) -> list[MinuteAgg]:
        out, self._closed = self._closed, []
        return out

    # ----------------------------------------------------------------- output
    def snapshot(
        self, now: datetime, *, feed_ok: bool, unavailable_reason: str | None = None
    ) -> dict[str, Any]:
        base: dict[str, Any] = {
            "source": self.source,
            "convention": "1 punto = 0.01 USD · 1 pip = 0.10 USD",
            "window_min": self.window_min,
            "session_basis": "giornata di trading (rollover 17:00 New York)",
            "rejected_quotes": self.rejected,
        }
        if not self.samples:
            return {
                **base,
                "state": "unavailable",
                "label": "FEED NON DISPONIBILE",
                "reason": unavailable_reason or "nessuna quotazione bid/ask ricevuta",
                "current": None,
                "last_update": None,
                "last_known": None,
            }
        last_ts, last = self.samples[-1]
        age = (now - last_ts).total_seconds()
        if not feed_ok or age > self.stale_after_s:
            return {
                **base,
                "state": "unavailable",
                "label": "FEED NON DISPONIBILE",
                "reason": unavailable_reason
                or (
                    "feed non affidabile"
                    if not feed_ok
                    else f"ultima quotazione di {age:.0f}s fa (limite {self.stale_after_s:.0f}s)"
                ),
                "current": None,
                "last_update": last_ts.isoformat(),
                "last_known": self._values(last),
                "last_known_age_s": round(age, 1),
            }
        vals = [v for _, v in self.samples]
        med = median(vals)
        prev = self.samples[-2][1] if len(self.samples) > 1 else None
        ratio = last / med if med > 0 else None
        if len(vals) < self.min_samples or ratio is None:
            state, label = "learning", "BASELINE IN COSTRUZIONE"
        elif ratio >= self.block_mult:
            state, label = "critical", "CRITICO"
        elif ratio >= self.warn_mult:
            state, label = "elevated", "ELEVATO"
        else:
            state, label = "normal", "NORMALE"
        widening = (
            state in ("elevated", "critical")
            and prev is not None
            and prev > 0
            and last >= WIDENING_VS_PREV * prev
        )
        return {
            **base,
            "state": state,
            "label": label,
            "reason": None,
            "current": self._values(last),
            "average": self._values(sum(vals) / len(vals)),
            "median": self._values(med),
            "session_max": self._values(self._day_max),
            "session_avg": self._values(self._day_sum / self._day_n) if self._day_n else None,
            "change": self._values(last - prev) if prev is not None else None,
            "ratio_vs_median": round(ratio, 3) if ratio is not None else None,
            "widening": widening,
            "samples": len(vals),
            "last_update": last_ts.isoformat(),
        }

    @staticmethod
    def _values(usd: float) -> dict[str, float]:
        return {"usd": round(usd, 5), "points": to_points(usd), "pips": to_pips(usd)}
