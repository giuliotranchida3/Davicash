"""Motore del rischio: stop, target, dimensione della posizione, protezioni.

NOTA IMPORTANTE: uno Stop Loss NON garantisce la perdita massima prevista. Gap di prezzo, slippage e spread
anomalo possono produrre perdite superiori. Il rischio calcolato include spread e slippage ASSUNTI, non garantiti.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from davicash.analysis.flow.profile import volume_profile
from davicash.trading.context import MarketContext
from davicash.trading.params import InstrumentSpec, RiskParams, StrategyParams


@dataclass
class Target:
    price: float
    source: str
    r: float


LIQUIDITY_SOURCES = ("massimo precedente", "minimo precedente", "Equal Highs", "Equal Lows")


@dataclass
class TradePlan:
    direction: str  # bull | bear
    tf: str
    entry: float
    entry_type: str  # limit | market
    sl: float
    targets: list[Target]
    lots: float
    risk_amount: float
    risk_pct: float
    loss_per_lot: float
    spread: float
    slippage: float
    spread_source: str  # observed | assumed
    invalidation: float
    invalidation_source: str
    atr: float
    space_r: float | None
    entry_zone: tuple[float, float] | None = None
    notes: list[str] = field(default_factory=list)
    # liquidità-obiettivo (massimo/minimo precedente o Equal Highs/Lows): livello GREZZO, senza margine
    liquidity_ref: float | None = None
    liquidity_source: str = ""

    @property
    def tps(self) -> list[float]:
        return [t.price for t in self.targets]

    def to_dict(self) -> dict[str, Any]:
        return {
            "direction": "BUY" if self.direction == "bull" else "SELL",
            "tf": self.tf,
            "entry": self.entry,
            "entry_type": self.entry_type,
            "sl": self.sl,
            "targets": [
                {"price": t.price, "source": t.source, "r": round(t.r, 2)} for t in self.targets
            ],
            "lots": self.lots,
            "risk_amount": self.risk_amount,
            "risk_pct": self.risk_pct,
            "loss_per_lot": self.loss_per_lot,
            "spread": self.spread,
            "slippage": self.slippage,
            "spread_source": self.spread_source,
            "invalidation": self.invalidation,
            "invalidation_source": self.invalidation_source,
            "atr": self.atr,
            "space_r": self.space_r,
            "entry_zone": self.entry_zone,
            "notes": self.notes,
            "liquidity_ref": self.liquidity_ref,
            "liquidity_source": self.liquidity_source,
        }


@dataclass
class PlanRejection:
    reason: str
    hard: bool = True


@dataclass
class OpenPos:
    direction: str
    entry: float
    risk_amount: float
    tf: str = "M15"
    fingerprint: str | None = None


@dataclass
class AccountState:
    realized_pnl_today: float = 0.0
    open_positions: list[OpenPos] = field(default_factory=list)  # pending + open


@dataclass
class GateInputs:
    data_ok: bool = True  # feed connesso e dati freschi
    spread_observed: float | None = None
    spread_median: float | None = None
    news_blackout: str | None = None  # motivo se attiva la sospensione
    known_fingerprints: frozenset[str] = frozenset()


@dataclass
class GateResult:
    blocks: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _round_step(x: float, step: float) -> float:
    return math.floor(x / step + 1e-9) * step


def size_position(
    risk_amount: float, loss_per_unit_price: float, inst: InstrumentSpec
) -> tuple[float, float, float] | str:
    """Lotti (arrotondati SEMPRE per difetto), rischio effettivo, perdita per lotto. Errore (str) se sotto il minimo."""
    loss_per_lot = loss_per_unit_price * inst.contract_size * inst.usd_to_account
    if loss_per_lot <= 0:
        return "distanza dello stop non valida"
    lots = min(_round_step(risk_amount / loss_per_lot, inst.lot_step), inst.max_lot)
    lots = round(lots, 8)
    if lots < inst.min_lot:
        return (
            f"rischio massimo {risk_amount:.2f} insufficiente per il lotto minimo {inst.min_lot} "
            f"(perdita per lotto {loss_per_lot:.2f})"
        )
    return lots, lots * loss_per_lot, loss_per_lot


def plan_trade(
    ctx: MarketContext,
    tf: str,
    i: int,
    d: str,
    ev: Any,
    rp: RiskParams,
    inst: InstrumentSpec,
    p: StrategyParams,
    spread_obs: float | None,
) -> TradePlan | PlanRejection:
    S = ctx.states[tf]
    bull = d == "bull"
    sgn = 1.0 if bull else -1.0
    c, a = S.bars[i].c, S.atr[i]
    assert a is not None
    spread = spread_obs if spread_obs is not None else rp.assumed_spread
    slip = max(rp.slippage_min, rp.slippage_atr * a)
    notes: list[str] = []

    # ---- ingresso: zona (FVG/OB) più vicina, altrimenti a mercato ----
    zones = [(z, st) for kind in ("fvg", "ob") for z, st in S.active_zones(i, kind, d)]
    best: tuple[float, Any, float] | None = None  # (distanza, zona, entry)
    for z, _ in zones:
        if z.bottom <= c <= z.top:
            cand = (0.0, z, c)
        elif bull and z.top < c and c - z.top <= rp.max_entry_distance_atr * a:
            cand = (c - z.top, z, z.top)
        elif (not bull) and z.bottom > c and z.bottom - c <= rp.max_entry_distance_atr * a:
            cand = (z.bottom - c, z, z.bottom)
        else:
            continue
        if best is None or cand[0] < best[0]:
            best = cand
    entry_zone = None
    if best:
        entry = best[2]
        entry_type = "market" if best[0] == 0.0 else "limit"
        entry_zone = (best[1].bottom, best[1].top)
        notes.append(
            f"ingresso sul bordo della zona {best[1].kind.upper()} {best[1].bottom:.2f}–{best[1].top:.2f}"
            if entry_type == "limit"
            else f"prezzo dentro la zona {best[1].kind.upper()}: ingresso a mercato"
        )
    else:
        entry, entry_type = c, "market"
        notes.append("nessuna zona vicina: ingresso a mercato")

    # ---- invalidazione ----
    cands: list[tuple[float, str]] = []
    if entry_zone:
        cands.append(
            (entry_zone[0] if bull else entry_zone[1], "bordo distale della zona d'ingresso")
        )
    sw = ev.confs.get("sweep")
    if sw is not None and sw.points > 0 and sw.data.get("extreme") is not None:
        cands.append((float(sw.data["extreme"]), "estremo dello sweep di liquidità"))
    swings = [
        s
        for s in S.swings_asof(i)
        if s.kind == ("low" if bull else "high") and (s.price < entry if bull else s.price > entry)
    ]
    if swings:
        s = max(swings, key=lambda x: x.idx)
        cands.append(
            (s.price, "ultimo minimo significativo" if bull else "ultimo massimo significativo")
        )
    if not cands:
        cands.append((entry - sgn * 2 * a, "fallback 2 ATR (nessuna struttura)"))
    inv, inv_src = min(cands) if bull else max(cands)
    if abs(entry - inv) > rp.max_sl_atr * a:  # troppo lontano: scegli il livello più vicino valido
        near = [
            x
            for x in cands
            if abs(entry - x[0]) <= rp.max_sl_atr * a and (x[0] < entry if bull else x[0] > entry)
        ]
        if not near:
            return PlanRejection(
                f"stop troppo ampio: invalidazione a {abs(entry - inv) / a:.1f} ATR (max {rp.max_sl_atr})"
            )
        inv, inv_src = max(near) if bull else min(near)
    # liquidità: se un pool EQL/EQH sta appena oltre l'invalidazione, lo stop va oltre il pool
    for z, _ in S.active_zones(i, "eql" if bull else "eqh"):
        lvl = z.bottom
        in_band = (inv - a <= lvl <= inv + 0.25 * a) if bull else (inv - 0.25 * a <= lvl <= inv + a)
        beyond = (lvl < inv) if bull else (lvl > inv)
        if in_band and beyond:
            inv, inv_src = lvl, "oltre il pool di liquidità " + ("EQL" if bull else "EQH")
    buffer = max(rp.sl_buffer_atr * a, 1.5 * spread + slip)
    sl = inv - sgn * buffer
    if abs(entry - sl) < rp.min_sl_atr * a:
        sl = entry - sgn * rp.min_sl_atr * a
        notes.append(
            f"stop portato al minimo {rp.min_sl_atr} ATR (non stretto per migliorare il R/R)"
        )
    risk_dist = abs(entry - sl)
    if (sl >= entry) if bull else (sl <= entry):
        return PlanRejection("stop non valido rispetto all'ingresso")

    # ---- target ----
    raw: list[tuple[float, str, bool]] = []
    swings_t = [
        s
        for s in S.swings_asof(i)
        if s.kind == ("high" if bull else "low") and (s.price > entry if bull else s.price < entry)
    ]
    for sw_ in swings_t:
        after = S.bars[sw_.idx + 1 : i + 1]
        if not after or (
            (max(b.h for b in after) <= sw_.price)
            if bull
            else (min(b.l for b in after) >= sw_.price)
        ):
            raw.append((sw_.price, "massimo precedente" if bull else "minimo precedente", True))
    for z, _ in S.active_zones(i, "eqh" if bull else "eql"):
        if (z.top > entry) if bull else (z.bottom < entry):
            raw.append((z.top if bull else z.bottom, "Equal Highs" if bull else "Equal Lows", True))
    opp = "bear" if bull else "bull"
    for kind, nm in (("ob", "Order Block"), ("fvg", "FVG")):
        for z, _ in S.active_zones(i, kind, opp):
            edge = z.bottom if bull else z.top
            if (edge > entry) if bull else (edge < entry):
                raw.append((edge, f"{nm} avversario", True))
    window = S.bars[max(0, i - p.profile_bars + 1) : i + 1]
    prof = volume_profile(window) if len(window) >= 20 else None
    if prof:
        tag = "tick_volume" if prof["basis"] == "tick_volume_estimate" else "tempo"
        for node, nm in [(prof["poc"], "POC"), *[(h, "HVN") for h in prof["hvn"]]]:
            if (node["price"] > entry) if bull else (node["price"] < entry):
                raw.append((node["price"], f"{nm} profilo ({tag})", False))
        v = prof["vah"] if bull else prof["val"]
        if (v > entry) if bull else (v < entry):
            raw.append((v, "VAH profilo" if bull else "VAL profilo", False))
    tb = rp.target_buffer_atr * a
    cl = sorted(
        (((x - sgn * tb), src, hard) for x, src, hard in raw if sgn * (x - sgn * tb - entry) > 0),
        key=lambda t: sgn * t[0],
    )
    merged: list[tuple[float, str, bool]] = []
    for x, src, hard in cl:
        if not merged or abs(x - merged[-1][0]) > rp.cluster_atr * a:
            merged.append((x, src, hard))
        elif hard and not merged[-1][2]:
            merged[-1] = (merged[-1][0], merged[-1][1], True)
    first_hard = next(((x, src) for x, src, hard in merged if hard), None)
    space_r = (sgn * (first_hard[0] - entry)) / risk_dist if first_hard else None
    if space_r is not None and space_r < rp.min_space_r:
        return PlanRejection(
            f"spazio insufficiente verso il primo ostacolo ({first_hard[1] if first_hard else ''}): {space_r:.1f}R < {rp.min_space_r}"
        )
    targets: list[Target] = []
    last = entry
    for thr in rp.tp_min_r:
        pick = next(
            (
                (x, src)
                for x, src, _hard in merged
                if sgn * (x - last) > 0 and sgn * (x - entry) / risk_dist >= thr
            ),
            None,
        )
        if pick is None:
            x = entry + sgn * max(
                thr * risk_dist, abs(last - entry) + 0.5 * risk_dist
            )  # sempre oltre il TP precedente
            tsrc = "rapporto R/R (nessun livello strutturale)"
        else:
            x, tsrc = pick
        targets.append(Target(x, tsrc, sgn * (x - entry) / risk_dist))
        last = x

    # liquidità-obiettivo: primo massimo/minimo precedente o Equal Highs/Lows nella direzione del trade.
    # Si salva il livello GREZZO (senza il margine `target_buffer_atr`): è il prezzo che "consuma" la liquidità.
    liq = next(((x + sgn * tb, src) for x, src, _h in merged if src in LIQUIDITY_SOURCES), None)

    # ---- dimensione (spread e slippage inclusi nel rischio per unità) ----
    risk_amount = rp.capital * rp.risk_per_trade_pct / 100
    sized = size_position(risk_amount, risk_dist + spread + slip, inst)
    if isinstance(sized, str):
        return PlanRejection(sized)
    lots, actual_risk, loss_per_lot = sized
    return TradePlan(
        d,
        tf,
        entry,
        entry_type,
        sl,
        targets,
        lots,
        actual_risk,
        100 * actual_risk / rp.capital,
        loss_per_lot,
        spread,
        slip,
        "observed" if spread_obs is not None else "assumed",
        inv,
        inv_src,
        a,
        space_r,
        entry_zone,
        notes,
        liquidity_ref=liq[0] if liq else None,
        liquidity_source=liq[1] if liq else "",
    )


def check_gates(
    plan: TradePlan, rp: RiskParams, acct: AccountState, g: GateInputs, atr_now: float
) -> GateResult:
    r = GateResult()
    if not g.data_ok:
        r.blocks.append("dati di mercato non affidabili (feed interrotto, in ritardo o incoerente)")
    if g.news_blackout:
        r.blocks.append(f"sospensione per notizie: {g.news_blackout}")
    limit = rp.capital * rp.daily_loss_limit_pct / 100
    if acct.realized_pnl_today <= -limit:
        r.blocks.append(
            f"limite di perdita giornaliero raggiunto ({acct.realized_pnl_today:.2f} ≤ -{limit:.2f})"
        )
    open_risk = sum(x.risk_amount for x in acct.open_positions)
    if (
        -acct.realized_pnl_today + open_risk + plan.risk_amount > limit + 1e-9
        and acct.realized_pnl_today > -limit
    ):
        r.blocks.append(
            "rischio giornaliero aggregato oltre il limite (perdite realizzate + rischio aperto + nuovo)"
        )
    if len(acct.open_positions) >= rp.max_concurrent:
        r.blocks.append(f"massimo {rp.max_concurrent} operazioni contemporanee raggiunto")
    if open_risk + plan.risk_amount > rp.capital * rp.max_aggregate_risk_pct / 100 + 1e-9:
        r.blocks.append("rischio aggregato aperto oltre il limite")
    for x in acct.open_positions:
        if x.direction != plan.direction:
            r.blocks.append("segnale opposto a una posizione già attiva (nessun hedging)")
            break
        if abs(x.entry - plan.entry) < rp.min_signal_distance_atr * atr_now:
            r.blocks.append("segnale troppo vicino a una posizione già attiva")
            break
    if g.spread_observed is not None and g.spread_median:
        if g.spread_observed > rp.spread_block_mult * g.spread_median:
            r.blocks.append(
                f"spread anomalo {g.spread_observed:.2f} (> {rp.spread_block_mult}× mediana {g.spread_median:.2f})"
            )
        elif g.spread_observed > rp.spread_warn_mult * g.spread_median:
            r.warnings.append(
                f"spread elevato {g.spread_observed:.2f} (> {rp.spread_warn_mult}× mediana)"
            )
    elif g.spread_observed is None:
        r.warnings.append(f"spread reale non disponibile: assunto {rp.assumed_spread:.2f}")
    r.warnings.append(
        "lo Stop Loss non garantisce la perdita massima: gap e slippage possono superarla"
    )
    return r
