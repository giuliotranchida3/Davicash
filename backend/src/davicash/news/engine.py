"""Calendario economico: parsing, classificazione per l'oro, finestre di sospensione, reazione del mercato.

Fonte reale: feed settimanale ForexFactory (nfs.faireconomy.media) - dato SCHEDULATO da una fonte terza, non verificato
da DAVICASH. Non include il valore 'effettivo': resta non disponibile. Gli eventi inseriti a mano hanno
`status` confirmed | unconfirmed (indiscrezione) e sono sempre mostrati con la loro fonte.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from davicash.data.types import ProviderError

IMPACT_ORDER = {"low": 1, "medium": 2, "high": 3}
# (regex sul titolo, categoria, evento 'chiave' per finestra estesa)
CLASSIFIERS: list[tuple[re.Pattern[str], str, bool]] = [
    (
        re.compile(
            r"federal funds rate|fomc (statement|press|rate)|interest rate decision", re.IGNORECASE
        ),
        "fed_rate",
        True,
    ),
    (re.compile(r"powell|fed chair", re.IGNORECASE), "powell", True),
    (re.compile(r"fomc (meeting )?minutes", re.IGNORECASE), "fed_minutes", False),
    (re.compile(r"fomc member|fed .*speaks", re.IGNORECASE), "fed_speech", False),
    (re.compile(r"\bcpi\b|consumer price", re.IGNORECASE), "cpi", True),
    (re.compile(r"\bpce\b", re.IGNORECASE), "pce", True),
    (re.compile(r"non-?farm|\bnfp\b|employment change", re.IGNORECASE), "nfp", True),
    (re.compile(r"unemployment rate", re.IGNORECASE), "unemployment", False),
    (re.compile(r"\bgdp\b", re.IGNORECASE), "gdp", False),
    (
        re.compile(r"treasury|bond auction|yield|note auction|bill auction", re.IGNORECASE),
        "yields",
        False,
    ),
    (re.compile(r"dollar|\bdxy\b", re.IGNORECASE), "dollar", False),
    (re.compile(r"ppi|retail sales|ism |pmi|jolts|claims", re.IGNORECASE), "us_data", False),
]
GOLD_RELEVANT = {
    "fed_rate",
    "powell",
    "fed_minutes",
    "fed_speech",
    "cpi",
    "pce",
    "nfp",
    "unemployment",
    "gdp",
    "yields",
    "dollar",
    "us_data",
    "geopolitical",
}


@dataclass(frozen=True, slots=True)
class NewsEvent:
    title: str
    currency: str
    impact: str  # low | medium | high
    ts: datetime  # UTC
    source: str
    forecast: str | None = None
    previous: str | None = None
    actual: str | None = None
    status: str = "confirmed"  # confirmed (calendario) | unconfirmed (indiscrezione)
    category: str = "other"
    key_event: bool = False
    tz_original: str | None = None
    url: str | None = None
    id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "currency": self.currency,
            "impact": self.impact,
            "ts": self.ts.isoformat(),
            "source": self.source,
            "forecast": self.forecast,
            "previous": self.previous,
            "actual": self.actual,
            "status": self.status,
            "category": self.category,
            "key_event": self.key_event,
            "tz_original": self.tz_original,
            "url": self.url,
        }


@dataclass(frozen=True)
class NewsParams:
    enabled: bool = True
    before_min: int = 15
    after_min: int = 15
    min_impact: str = "high"  # sospende per eventi >= questo impatto (USD o geopolitici)
    currencies: tuple[str, ...] = ("USD",)
    # finestre estese per categoria (prima, dopo) in minuti: configurabili
    extended: dict[str, tuple[int, int]] = field(
        default_factory=lambda: {
            "fed_rate": (30, 60),
            "powell": (30, 45),
            "nfp": (30, 30),
            "cpi": (30, 30),
            "pce": (20, 20),
        }
    )
    upcoming_alert_min: int = 30


def classify(title: str) -> tuple[str, bool]:
    for rx, cat, key in CLASSIFIERS:
        if rx.search(title):
            return cat, key
    return "other", False


def make_id(source: str, title: str, ts: datetime) -> str:
    return hashlib.sha1(f"{source}|{title}|{ts.isoformat()}".encode()).hexdigest()[:16]


def parse_faireconomy(rows: list[dict[str, Any]]) -> list[NewsEvent]:
    """Formato: [{title,country,date(ISO con offset),impact,forecast,previous}]. Errori -> ProviderError."""
    if not isinstance(rows, list):
        raise ProviderError("calendario: risposta inattesa")
    out: list[NewsEvent] = []
    for r in rows:
        try:
            raw_date = str(r["date"])
            dt = datetime.fromisoformat(raw_date)
            if dt.tzinfo is None:
                raise ValueError("data senza fuso orario")
            impact = str(r["impact"]).strip().lower()
            if impact == "holiday":
                continue
            if impact not in IMPACT_ORDER:
                raise ValueError(f"impatto sconosciuto: {impact}")
            title, cur = str(r["title"]).strip(), str(r["country"]).strip().upper()
        except (KeyError, ValueError, TypeError) as exc:
            raise ProviderError(
                f"calendario: evento non valido ({type(exc).__name__}: {exc})"
            ) from exc
        cat, key = classify(title)
        ts = dt.astimezone(UTC)
        out.append(
            NewsEvent(
                title,
                cur,
                impact,
                ts,
                "forexfactory-calendar",
                (r.get("forecast") or None),
                (r.get("previous") or None),
                None,
                "confirmed",
                cat,
                key,
                raw_date[19:] or "Z",
                None,
                make_id("ff", title, ts),
            )
        )
    return sorted(out, key=lambda e: e.ts)


def window(e: NewsEvent, p: NewsParams) -> tuple[timedelta, timedelta]:
    b, a = p.extended.get(e.category, (p.before_min, p.after_min))
    return timedelta(minutes=max(b, p.before_min)), timedelta(minutes=max(a, p.after_min))


def relevant(e: NewsEvent, p: NewsParams) -> bool:
    cur_ok = e.currency in p.currencies or e.category == "geopolitical"
    return (
        cur_ok
        and IMPACT_ORDER[e.impact] >= IMPACT_ORDER[p.min_impact]
        and e.status == "confirmed"  # le indiscrezioni si mostrano ma NON sospendono mai i segnali
    )


@dataclass
class Blackout:
    active: bool
    event: NewsEvent | None = None
    reason: str | None = None
    starts: datetime | None = None
    ends: datetime | None = None


def blackout(now: datetime, events: list[NewsEvent], p: NewsParams) -> Blackout:
    """Sospensione dei nuovi segnali prima/dopo eventi rilevanti. Deterministica."""
    if not p.enabled:
        return Blackout(False)
    for e in events:
        if not relevant(e, p):
            continue
        b, a = window(e, p)
        if e.ts - b <= now <= e.ts + a:
            where = "prima" if now < e.ts else "dopo"
            return Blackout(
                True,
                e,
                f"{e.title} ({e.currency}, {e.impact}) alle {e.ts:%H:%M} UTC: finestra {where} l'evento "
                f"[-{int(b.total_seconds() // 60)}/+{int(a.total_seconds() // 60)} min]",
                e.ts - b,
                e.ts + a,
            )
    return Blackout(False)


def upcoming(
    now: datetime, events: list[NewsEvent], hours: float = 48, min_impact: str = "low"
) -> list[NewsEvent]:
    lim = now + timedelta(hours=hours)
    return [
        e
        for e in events
        if now - timedelta(hours=1) <= e.ts <= lim
        and IMPACT_ORDER[e.impact] >= IMPACT_ORDER[min_impact]
    ]


def reaction(bars: list[Any], event_ts: datetime, atr_value: float | None) -> dict[str, Any] | None:
    """Reazione OSSERVATA dal prezzo (barre M1): variazione a 15 e 60 minuti dall'evento, in prezzo e in ATR.
    Non attribuisce la causa: è solo cosa è accaduto al prezzo dopo l'orario dell'evento."""
    before = [b for b in bars if b.ts < event_ts]
    if not before:
        return None
    ref = before[-1].c
    out: dict[str, Any] = {"reference_price": ref, "quality": "observed"}
    for label, mins in (("15m", 15), ("60m", 60)):
        end = event_ts + timedelta(minutes=mins)
        w = [b for b in bars if event_ts <= b.ts < end]
        if not w or w[-1].ts + timedelta(minutes=1) < end - timedelta(minutes=1):
            out[label] = None  # finestra non ancora completa o dati mancanti
            continue
        hi, lo, last = max(b.h for b in w), min(b.l for b in w), w[-1].c
        out[label] = {
            "change": last - ref,
            "range": hi - lo,
            "max_up": hi - ref,
            "max_down": ref - lo,
            "change_atr": (last - ref) / atr_value if atr_value else None,
        }
    return out
