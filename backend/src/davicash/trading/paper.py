"""Simulazione di un'operazione: STESSA funzione per paper trading live e backtest.

Ipotesi PRUDENTI dichiarate:
- barre con prezzi mid; ask = mid + spread/2, bid = mid - spread/2 (spread fisso assunto se non osservato);
- ingresso limit: eseguito se il prezzo eseguibile lo tocca (gap: al prezzo di apertura, mai peggio del limite);
  ingresso a mercato: all'apertura della barra successiva + slippage;
- stop: uscita a stop ± slippage (o al prezzo di apertura in caso di gap oltre lo stop);
- take profit: eseguiti al livello (limit), senza slippage;
- SE nella stessa barra sono toccati sia lo stop sia un target (ordine intrabar ignoto) si assume lo STOP per primo;
- dopo il TP1 lo stop va a pareggio (se abilitato); se nella stessa barra il prezzo tocca anche il pareggio, si assume uscita a pareggio;
- commissioni per lotto e per lato; swap per ogni rollover (17:00 New York, mercoledì = 3 notti) in valuta del conto.
Se si simula su barre M1 l'ambiguità intrabar si riduce al minuto.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from davicash.analysis.flow.types import FBar
from davicash.trading.params import InstrumentSpec, RiskParams, SimParams
from davicash.trading.risk import TradePlan

NY = ZoneInfo("America/New_York")
FINAL = {"closed_tp3", "closed_sl", "closed_be", "cancelled", "expired"}


@dataclass
class SimEvent:
    ts: datetime
    type: str  # created entry tp1 tp2 tp3 sl be cancelled expired
    price: float | None = None
    lots: float = 0.0
    note: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "ts": self.ts.isoformat(),
            "type": self.type,
            "price": self.price,
            "lots": self.lots,
            "note": self.note,
        }


@dataclass
class TradeResult:
    status: str
    filled: bool = False
    entry_ts: datetime | None = None
    entry_price: float | None = None
    exit_ts: datetime | None = None
    events: list[SimEvent] = field(default_factory=list)
    pnl: float = 0.0
    r: float | None = None
    costs: dict[str, float] = field(default_factory=dict)
    ambiguous_bars: int = 0
    lots_open: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def final(self) -> bool:
        return self.status in FINAL


def rollover_nights(t0: datetime, t1: datetime) -> int:
    """Notti di swap tra t0 e t1: un rollover alle 17:00 NY di ogni giorno feriale (mercoledì = 3)."""
    if t1 <= t0:
        return 0
    d = t0.astimezone(NY).date()
    end = t1.astimezone(NY).date()
    n = 0
    while d <= end:
        roll = datetime(d.year, d.month, d.day, 17, tzinfo=NY)
        if t0 < roll <= t1 and d.weekday() < 5:
            n += 3 if d.weekday() == 2 else 1
        d += timedelta(days=1)
    return n


def simulate(
    plan: TradePlan,
    bars: list[FBar],
    created_ts: datetime,
    expire_ts: datetime,
    rp: RiskParams,
    inst: InstrumentSpec,
    sim: SimParams,
) -> TradeResult:
    """`bars`: barre (preferibilmente M1) successive alla chiusura della barra del segnale, in ordine."""
    bull = plan.direction == "bull"
    sgn = 1.0 if bull else -1.0
    half = sim.spread / 2
    slip = plan.slippage
    units_per_lot = inst.contract_size * inst.usd_to_account
    res = TradeResult("pending")
    res.events.append(
        SimEvent(
            created_ts, "created", plan.entry, plan.lots, f"{plan.entry_type} {plan.direction}"
        )
    )
    sl = plan.sl
    tps = list(plan.tps)
    split = list(rp.tp_split)
    lots_left = plan.lots
    entry_px: float | None = None
    next_tp = 0
    gross = 0.0
    commission = 0.0
    swap = 0.0
    at_be = False

    def leg(exit_px: float, lots: float, ts: datetime) -> None:
        nonlocal gross, commission, swap
        assert entry_px is not None
        gross += sgn * (exit_px - entry_px) * lots * units_per_lot
        commission += sim.commission_per_lot * lots
        nights = rollover_nights(res.entry_ts or ts, ts)
        swap += (
            lots * nights * (sim.swap_long_per_lot_night if bull else sim.swap_short_per_lot_night)
        )

    for k, b in enumerate(bars):
        # ----- prezzi eseguibili -----
        bid_o, bid_h, bid_l = b.o - half, b.h - half, b.l - half
        ask_o, ask_h, ask_l = b.o + half, b.h + half, b.l + half
        if entry_px is None:
            if b.ts >= expire_ts:
                res.status = "expired"
                res.events.append(
                    SimEvent(b.ts, "expired", None, 0, "ordine non eseguito entro la validità")
                )
                res.exit_ts = b.ts
                break
            # invalidazione o obiettivo raggiunto prima dell'ingresso
            if (b.c <= sl) if bull else (b.c >= sl):
                res.status = "cancelled"
                res.events.append(
                    SimEvent(
                        b.ts,
                        "cancelled",
                        b.c,
                        0,
                        "invalidato prima dell'ingresso (chiusura oltre lo stop)",
                    )
                )
                res.exit_ts = b.ts
                break
            if plan.entry_type == "market":
                entry_px = (ask_o + slip) if bull else (bid_o - slip)
            else:
                touched = (ask_l <= plan.entry) if bull else (bid_h >= plan.entry)
                if not touched:
                    if (bid_h >= tps[0]) if bull else (ask_l <= tps[0]):
                        res.status = "cancelled"
                        res.events.append(
                            SimEvent(b.ts, "cancelled", tps[0], 0, "TP1 raggiunto senza ingresso")
                        )
                        res.exit_ts = b.ts
                        break
                    continue
                entry_px = min(plan.entry, ask_o) if bull else max(plan.entry, bid_o)
            res.filled, res.entry_ts, res.entry_price, res.status = True, b.ts, entry_px, "open"
            res.events.append(SimEvent(b.ts, "entry", entry_px, plan.lots))
            commission += sim.commission_per_lot * plan.lots
            # gap oltre lo stop già all'ingresso
            if (bid_o <= sl) if bull else (ask_o >= sl):
                px = bid_o if bull else ask_o
                leg(px, lots_left, b.ts)
                res.events.append(
                    SimEvent(b.ts, "sl", px, lots_left, "gap oltre lo stop all'ingresso")
                )
                lots_left, res.status, res.exit_ts = 0.0, "closed_sl", b.ts
                break
        # ----- gestione posizione aperta (stessa barra dell'ingresso inclusa: ipotesi prudente) -----
        stop_hit = (bid_l <= sl) if bull else (ask_h >= sl)
        tp_hit = next_tp < 3 and ((bid_h >= tps[next_tp]) if bull else (ask_l <= tps[next_tp]))
        if stop_hit:
            if tp_hit:
                res.ambiguous_bars += 1
                res.notes.append("stop e target nella stessa barra: assunto lo stop")
            gap = (bid_o <= sl) if bull else (ask_o >= sl)
            px = (bid_o if bull else ask_o) if gap else sl - sgn * slip
            leg(px, lots_left, b.ts)
            kind = "be" if at_be else "sl"
            res.events.append(SimEvent(b.ts, kind, px, lots_left, "gap" if gap else ""))
            lots_left, res.status, res.exit_ts = 0.0, "closed_be" if at_be else "closed_sl", b.ts
            break
        done = False
        while next_tp < 3 and ((bid_h >= tps[next_tp]) if bull else (ask_l <= tps[next_tp])):
            share = plan.lots * split[next_tp] if next_tp < 2 else lots_left
            share = min(share, lots_left)
            leg(tps[next_tp], share, b.ts)
            lots_left -= share
            res.events.append(SimEvent(b.ts, f"tp{next_tp + 1}", tps[next_tp], share))
            next_tp += 1
            res.status = f"tp{next_tp}" if next_tp < 3 else "closed_tp3"
            if next_tp == 1 and rp.breakeven_after_tp1 and entry_px is not None:
                sl, at_be = entry_px, True
                if (bid_l <= sl) if bull else (ask_h >= sl):  # tocca anche il pareggio: assunto
                    res.ambiguous_bars += 1
                    res.notes.append("TP1 e pareggio nella stessa barra: assunta uscita a pareggio")
                    leg(sl, lots_left, b.ts)
                    res.events.append(SimEvent(b.ts, "be", sl, lots_left))
                    lots_left, res.status, res.exit_ts, done = 0.0, "closed_be", b.ts, True
                    break
            if lots_left <= 1e-9:
                res.exit_ts, done = b.ts, True
                break
        if done:
            break
    res.lots_open = max(0.0, lots_left)
    res.costs = {"commission": commission, "swap": swap}
    res.pnl = gross - commission + swap
    if res.filled:
        res.r = res.pnl / plan.risk_amount if plan.risk_amount else None
    return res
