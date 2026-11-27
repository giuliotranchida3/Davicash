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
from typing import Any
from zoneinfo import ZoneInfo

from davicash.analysis.flow.types import FBar
from davicash.trading.params import DecayParams, InstrumentSpec, RiskParams, SimParams
from davicash.trading.risk import TradePlan

NY = ZoneInfo("America/New_York")
FINAL = {
    "closed_tp3",
    "closed_sl",
    "closed_be",
    "cancelled",  # annullato a mano (o storico precedente al Time-Decay)
    "expired",  # SCADUTO: candele di validità esaurite senza ingresso
    "invalidated",  # INVALIDATO: setup non più valido prima dell'ingresso
    "liquidity_consumed",  # LIQUIDITÀ CONSUMATA: obiettivo di liquidità raggiunto prima dell'ingresso
}


@dataclass
class SimEvent:
    ts: datetime
    type: str  # created entry tp1 tp2 tp3 sl be cancelled expired invalidated liquidity_consumed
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
    # Time-Decay (solo segnali non ancora eseguiti): candele trascorse/rimanenti e motivo dell'eventuale chiusura
    decay: dict[str, Any] = field(default_factory=dict)
    # escursioni dell'operazione (prezzi): massima favorevole/sfavorevole mentre era aperta, e rischio iniziale per unità
    mfe: float | None = None
    mae: float | None = None
    risk_dist: float = 0.0
    # gestione: break-even (prezzo e quota dei costi coperti) quando scatta dopo TP1
    mgmt: dict[str, Any] = field(default_factory=dict)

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


def fmt_px(x: float) -> str:
    return f"{x:.2f}"


def simulate(
    plan: TradePlan,
    bars: list[FBar],
    created_ts: datetime,
    expire_ts: datetime,
    rp: RiskParams,
    inst: InstrumentSpec,
    sim: SimParams,
    *,
    tf_minutes: int | None = None,
    max_bars: int | None = None,
    decay: DecayParams | None = None,
) -> TradeResult:
    """`bars`: barre (preferibilmente M1) successive alla chiusura della barra del segnale, in ordine.

    Time-Decay (solo prima dell'ingresso; un'operazione già eseguita non viene mai toccata):
    - se `tf_minutes` e `max_bars` sono dati, la validità si conta in CANDELE del timeframe del segnale
      (numerate dalla chiusura della barra del segnale; il mercato chiuso non produce candele): dopo
      `max_bars` candele complete senza ingresso l'ordine è SCADUTO. Altrimenti vale `expire_ts` (orologio);
    - `decay.tp1_before_entry`: TP1 raggiunto senza ingresso -> INVALIDATO;
    - `decay.liquidity_check`: liquidità-obiettivo (`plan.liquidity_ref`) raggiunta senza ingresso -> LIQUIDITÀ CONSUMATA.
    Se nella stessa barra il prezzo tocca l'ingresso E un livello di annullamento, l'ordine è eseguito (ipotesi prudente)."""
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
    seen_candles: set[int] = set()
    mfe = mae = 0.0
    res.risk_dist = abs(plan.entry - plan.sl)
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
            # ----- Time-Decay: solo ordini NON ancora eseguiti -----
            if tf_minutes is not None and max_bars is not None:
                idx = max(0, int((b.ts - created_ts).total_seconds() // (tf_minutes * 60)))
                seen_candles.add(idx)
                elapsed = sum(1 for k in seen_candles if k < idx)  # candele COMPLETE senza ingresso
                within = int((b.ts - created_ts).total_seconds() // 60) % tf_minutes + 1
                res.decay.update(
                    tf_minutes=tf_minutes,
                    max_bars=max_bars,
                    elapsed_bars=min(elapsed, max_bars),
                    remaining_bars=max(0, max_bars - elapsed),
                    minutes_into_candle=within,
                    # minuti alla scadenza SE il mercato resta aperto (a mercato chiuso le candele non scorrono)
                    time_left_min=max(0, (max_bars - elapsed) * tf_minutes - within),
                    last_bar_ts=b.ts.isoformat(),
                )
                expired = elapsed >= max_bars
                why = f"scaduto: {max_bars} candele {plan.tf} senza ingresso"
            else:
                expired = b.ts >= expire_ts
                why = "ordine non eseguito entro la validità"
            if expired:
                res.status = "expired"
                res.events.append(SimEvent(b.ts, "expired", None, 0, why))
                res.decay["reason_code"] = "limit_expired"
                res.decay["reason"] = why
                res.exit_ts = b.ts
                break
            if plan.entry_type == "market":
                entry_px = (ask_o + slip) if bull else (bid_o - slip)
            else:
                touched = (ask_l <= plan.entry) if bull else (bid_h >= plan.entry)
                if not touched:
                    # liquidità-obiettivo già raggiunta: il motivo del segnale è stato consumato (rivalutazione immediata)
                    liq = plan.liquidity_ref
                    if (
                        liq is not None
                        and (decay is None or decay.liquidity_check)
                        and ((bid_h >= liq) if bull else (ask_l <= liq))
                    ):
                        why = (
                            f"liquidità consumata: raggiunto {fmt_px(liq)} ({plan.liquidity_source}) "
                            "senza ingresso"
                        )
                        res.status = "liquidity_consumed"
                        res.events.append(SimEvent(b.ts, "liquidity_consumed", liq, 0, why))
                        res.decay["reason_code"] = "liquidity_consumed"
                        res.decay["reason"] = why
                        res.exit_ts = b.ts
                        break
                    # TP1 raggiunto senza ingresso: obiettivo già consumato, niente ingresso tardivo
                    if (decay is None or decay.tp1_before_entry) and (
                        (bid_h >= tps[0]) if bull else (ask_l <= tps[0])
                    ):
                        why = f"TP1 {fmt_px(tps[0])} raggiunto senza ingresso"
                        res.status = "invalidated"
                        res.events.append(SimEvent(b.ts, "invalidated", tps[0], 0, why))
                        res.decay["reason_code"] = "tp1_before_entry"
                        res.decay["reason"] = why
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
        # escursioni: adverse sempre (prudente); favorevole solo se lo stop non è toccato nella barra (ordine intrabar
        # ignoto: si assume lo stop per primo) e, nella barra dell'ingresso, solo fino alla chiusura
        assert entry_px is not None
        mae = max(mae, (entry_px - bid_l) if bull else (ask_h - entry_px))
        if not stop_hit:
            if b.ts == res.entry_ts:
                mfe = max(mfe, (b.c - half - entry_px) if bull else (entry_px - (b.c + half)))
            else:
                mfe = max(mfe, (bid_h - entry_px) if bull else (entry_px - ask_l))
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
                # pareggio NETTO: il prezzo di uscita copre le commissioni (entrata e uscita) dei lotti rimasti.
                # Lo spread è già nel prezzo di ingresso (acquisto all'ask, uscita al bid). Swap non incluso.
                off = (
                    2 * sim.commission_per_lot / units_per_lot
                    if rp.breakeven_net and units_per_lot > 0
                    else 0.0
                )
                sl, at_be = entry_px + sgn * off, True
                res.mgmt.update(
                    be_set_ts=b.ts.isoformat(),
                    be_price=round(sl, 5),
                    be_offset=round(off, 5),
                    be_basis="commissioni impostate (non ricavate dal broker)"
                    if off
                    else "nessuna commissione configurata",
                )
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
    if res.filled:
        res.mfe, res.mae = mfe, mae
    res.costs = {"commission": commission, "swap": swap}
    res.pnl = gross - commission + swap
    if res.filled:
        res.r = res.pnl / plan.risk_amount if plan.risk_amount else None
    return res
