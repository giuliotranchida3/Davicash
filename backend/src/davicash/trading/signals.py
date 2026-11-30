"""Motore dei segnali: punteggio 0-100 per FAMIGLIE di conferme, deterministico e verificabile.

Regole di integrità:
- ogni famiglia conta al massimo una volta (es. 'structure' = il migliore tra CHoCH confermato / CHoCH / BOS,
  perché derivano dalla stessa rottura; 'ema' = il breakout oppure il semplice lato della EMA);
- l'Order Block conta solo se NON nasce dalla stessa rottura già contata dalla famiglia 'structure';
- i pesi sono in StrategyParams.weights (somma 100) e ogni conferma riporta gli eventi che la provano.
Nessun segnale casuale: stessi dati e parametri => stessa decisione (testato).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from davicash.radar.adjust import RadarCtx, radar_adjust
from davicash.trading.context import MarketContext, TFState
from davicash.trading.params import STRATEGY_VERSION, InstrumentSpec, RiskParams, StrategyParams
from davicash.trading.risk import (
    AccountState,
    GateInputs,
    PlanRejection,
    TradePlan,
    check_gates,
    plan_trade,
)

NO_TRADE_TEXT = "NESSUNA OPERAZIONE – CONDIZIONI NON FAVOREVOLI."
IT = {"bull": "rialzista", "bear": "ribassista"}


@dataclass
class Conf:
    family: str
    label: str
    points: float
    max_points: float
    evidence: list[str] = field(default_factory=list)
    note: str = ""
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class DirEval:
    direction: str
    confs: dict[str, Conf]
    vetoes: list[str]
    anchor: str
    structure_ts: datetime | None = None
    structure_level: float | None = None

    @property
    def raw_score(self) -> float:
        return sum(c.points for c in self.confs.values())


@dataclass
class Decision:
    kind: str  # no_trade | watch | signal | blocked
    tf: str
    asof_ts: datetime  # apertura della barra valutata
    text: str
    direction: str | None = None
    score: float = 0.0
    level: str = "none"
    scores: dict[str, float] = field(default_factory=dict)
    confs: dict[str, Conf] = field(default_factory=dict)
    plan: TradePlan | None = None
    reasons: list[str] = field(default_factory=list)  # perché NESSUNA OPERAZIONE / watch
    blocks: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fingerprint: str | None = None
    explanation: list[str] = field(default_factory=list)
    families: list[str] = field(default_factory=list)
    radar: dict[str, Any] = field(
        default_factory=dict
    )  # controlli del Radar, punti e vista usata (spiegabilità)

    @property
    def actionable(self) -> bool:
        return self.kind == "signal"


def _ev(tf: str, e: Any) -> str:
    return f"{tf}:{e.kind}@{e.ts.isoformat()}"


def _near(z_top: float, z_bot: float, c: float, a: float, near_atr: float) -> float | None:
    """1.0 se il prezzo è dentro la zona, 0.7 se vicino (entro near_atr ATR), altrimenti None."""
    if z_bot <= c <= z_top:
        return 1.0
    dist = (z_bot - c) if c < z_bot else (c - z_top)
    return 0.7 if dist <= near_atr * a else None


def evaluate_direction(ctx: MarketContext, tf: str, i: int, d: str, p: StrategyParams) -> DirEval:
    S: TFState = ctx.states[tf]
    W, L = p.weights, p.lookback_bars
    suf = d
    bar, c, e, a = S.bars[i], S.bars[i].c, S.ema[i], S.atr[i]
    assert e is not None and a is not None
    confs: dict[str, Conf] = {}
    vetoes: list[str] = []
    bull = d == "bull"

    # --- EMA 21 (una sola conferma: breakout confermato oppure lato della media) ---
    brk = S.recent(i, L, [f"ema_break_{suf}"])
    fbk = S.recent(i, L, [f"false_breakout_{suf}"])
    valid = [x for x in brk if not any(f.ts > x.ts for f in fbk)]
    side_ok = c > e if bull else c < e
    slope = e - (S.ema[i - 1] or e)
    if valid:
        confs["ema"] = Conf(
            "ema",
            f"Breakout {IT[d]} confermato oltre EMA 21",
            W["ema"],
            W["ema"],
            [_ev(tf, valid[-1])],
        )
    elif side_ok:
        agree = slope > 0 if bull else slope < 0
        fr = 8 / 12 if agree else 4 / 12
        confs["ema"] = Conf(
            "ema",
            f"Prezzo {'sopra' if bull else 'sotto'} EMA 21 (pendenza {'concorde' if agree else 'non concorde'})",
            W["ema"] * fr,
            W["ema"],
            [f"{tf}:close_vs_ema@{bar.ts.isoformat()}"],
        )
    # --- pattern a candela ---
    pk = {
        "bull": {"bullish_engulfing": 1.0, "morning_star": 0.8, "hammer": 0.6},
        "bear": {"bearish_engulfing": 1.0, "evening_star": 0.8, "shooting_star": 0.6},
    }[d]
    pats = S.recent(i, L, list(pk))
    if pats:
        best = max(pats, key=lambda x: (pk[x.kind], x.ts))
        confs["pattern"] = Conf(
            "pattern",
            best.kind.replace("_", " ").capitalize(),
            W["pattern"] * pk[best.kind],
            W["pattern"],
            [_ev(tf, best)],
        )
    # --- struttura: la rottura migliore (stessa rottura => una sola conferma) ---
    sk = {f"choch_confirmed_{suf}": 1.0, f"choch_{suf}": 0.87, f"bos_{suf}": 0.8}
    cand = S.recent(i, L, list(sk))
    falses = S.recent(i, L, [f"false_bos_{suf}", f"false_choch_{suf}"])
    cand = [x for x in cand if not any(f.ts > x.ts for f in falses)]
    structure_ts: datetime | None = None
    structure_level: float | None = None
    anchor = f"bar:{bar.ts.isoformat()}"
    if cand:
        best = max(cand, key=lambda x: (sk[x.kind], x.ts))
        lab = {"bos": "BOS", "choch": "CHoCH", "choch_confirmed": "CHoCH confermato"}[
            best.kind.rsplit("_", 1)[0]
        ]
        confs["structure"] = Conf(
            "structure",
            f"{lab} {IT[d]}",
            W["structure"] * sk[best.kind],
            W["structure"],
            [_ev(tf, best)],
            data={"level": best.details.get("level")},
        )
        structure_ts, structure_level = best.ts, best.details.get("level")
        anchor = f"{tf}:{best.kind.rsplit('_', 1)[0]}@{best.ts.isoformat()}"
    # --- FVG / OB (zone note alla barra i) ---
    fvg_best: tuple[float, Any] | None = None
    for z, st in S.active_zones(i, "fvg", d):
        if st in ("open", "partial"):
            r = _near(z.top, z.bottom, c, a, p.zone_near_atr)
            if r and (fvg_best is None or r > fvg_best[0]):
                fvg_best = (r, z)
    if fvg_best:
        z = fvg_best[1]
        confs["fvg"] = Conf(
            "fvg",
            f"FVG {IT[d]} {'in corso' if fvg_best[0] == 1.0 else 'vicino'} ({z.bottom:.2f}–{z.top:.2f})",
            W["fvg"] * fvg_best[0],
            W["fvg"],
            [f"{tf}:fvg_{d}@{z.formed_ts.isoformat()}"],
            data={"top": z.top, "bottom": z.bottom},
        )
    ob_best: tuple[float, Any] | None = None
    for z, st in S.active_zones(i, "ob", d):
        r = _near(z.top, z.bottom, c, a, p.zone_near_atr)
        if r and (ob_best is None or r > ob_best[0]):
            ob_best = (r, z)
    if ob_best:
        z = ob_best[1]
        if structure_ts is not None and z.formed_ts == structure_ts:
            confs["ob"] = Conf(
                "ob",
                "Order Block non conteggiato (nato dalla stessa rottura già contata)",
                0.0,
                W["ob"],
                [f"{tf}:ob_{d}@{z.formed_ts.isoformat()}"],
                note="evitato doppio conteggio",
            )
        else:
            confs["ob"] = Conf(
                "ob",
                f"Order Block {IT[d]} {'in corso' if ob_best[0] == 1.0 else 'vicino'} ({z.bottom:.2f}–{z.top:.2f})",
                W["ob"] * ob_best[0],
                W["ob"],
                [f"{tf}:ob_{d}@{z.formed_ts.isoformat()}"],
                data={"top": z.top, "bottom": z.bottom},
            )
    # --- sweep di liquidità ---
    sw, rc = ("sweep_low", "sweep_reclaim_low") if bull else ("sweep_high", "sweep_reclaim_high")
    sweeps = S.recent(i, L, [sw])
    if sweeps:
        s0 = sweeps[-1]
        reclaimed = [x for x in S.recent(i, L, [rc]) if x.ts >= s0.ts]
        fr = 1.0 if reclaimed else 0.5
        confs["sweep"] = Conf(
            "sweep",
            f"Sweep dei {'minimi' if bull else 'massimi'} {'con rientro' if reclaimed else 'senza rientro'}",
            W["sweep"] * fr,
            W["sweep"],
            [_ev(tf, s0)] + ([_ev(tf, reclaimed[-1])] if reclaimed else []),
            data={"extreme": s0.details.get("extreme"), "level": s0.details.get("level")},
        )
    # --- volume / pressione ---
    pr = S.recent(i, L, ["buy_pressure" if bull else "sell_pressure"])
    if pr:
        x = pr[-1]
        tick = x.details.get("size_basis") == "tick_volume"
        confs["volume"] = Conf(
            "volume",
            f"Pressione {'compratrice' if bull else 'venditrice'} con volume tick"
            if tick
            else f"Pressione {'compratrice' if bull else 'venditrice'} da range/ATR (nessun volume disponibile)",
            W["volume"] * (1.0 if tick else 0.5),
            W["volume"],
            [_ev(tf, x)],
            note="stima da posizione della chiusura nel range",
        )
    # --- contesto dei timeframe superiori ---
    htfs = p.htf_map.get(tf, ())
    t_close = S.close_ts[i]
    if htfs:
        share = W["htf"] / len(htfs)
        got, opposed, avail, notes = 0.0, 0, 0, []
        for h in htfs:
            H = ctx.states.get(h)
            if H is None or H.status != "ok":
                notes.append(f"{h}: dati insufficienti")
                continue
            j = H.closed_index_at(t_close)
            if j < p.min_bars or H.ema[j] is None:
                notes.append(f"{h}: dati insufficienti")
                continue
            avail += 1
            tr = H.trend(j)
            side = "bull" if H.bars[j].c > H.ema[j] else "bear"  # type: ignore[operator]
            n_agree = int(tr == d) + int(side == d)
            got += share * (1.0 if n_agree == 2 else 0.5 if n_agree == 1 else 0.0)
            if tr is not None and tr != d and side != d:
                opposed += 1
            notes.append(
                f"{h}: trend {IT.get(tr or '', 'n/d')}, prezzo {'sopra' if side == 'bull' else 'sotto'} EMA21"
            )
        if got > 0:
            confs["htf"] = Conf(
                "htf",
                f"Contesto {IT[d]} sui timeframe superiori",
                got,
                W["htf"],
                [f"{h}:htf" for h in htfs],
                note="; ".join(notes),
            )
        else:
            confs["htf"] = Conf(
                "htf",
                "Contesto timeframe superiori non favorevole o non disponibile",
                0.0,
                W["htf"],
                [],
                note="; ".join(notes),
            )
        if p.require_htf_data and avail < len(htfs):
            vetoes.append(
                f"dati insufficienti sui timeframe superiori ({'; '.join(n for n in notes if 'insufficienti' in n)})"
            )
        if p.veto_htf_opposed and avail > 0 and opposed == avail:
            vetoes.append(f"timeframe superiori contrari ({', '.join(notes)})")
    # --- veto: prezzo già esteso (niente inseguimento) ---
    ext = (c - e) if bull else (e - c)
    if ext > p.max_extension_atr * a:
        vetoes.append(f"prezzo già esteso: {ext / a:.1f} ATR dalla EMA 21 (inseguimento)")
    if structure_level is not None:
        run = (c - structure_level) if bull else (structure_level - c)
        if run > p.chase_break_atr * a:
            vetoes.append(
                f"breakout già esteso: {run / a:.1f} ATR oltre il livello rotto (inseguimento)"
            )
    return DirEval(d, confs, vetoes, anchor, structure_ts, structure_level)


def space_points(space_r: float | None, rp: RiskParams, W: dict[str, float]) -> tuple[float, str]:
    if space_r is None:
        return W["space"], "nessun ostacolo strutturale nel periodo analizzato"
    if space_r >= 2.0:
        return W["space"], f"spazio {space_r:.1f}R verso il primo ostacolo"
    if space_r >= 1.5:
        return W["space"] * 0.75, f"spazio {space_r:.1f}R verso il primo ostacolo"
    if space_r >= rp.min_space_r:
        return W["space"] * 0.5, f"spazio {space_r:.1f}R verso il primo ostacolo"
    return 0.0, f"spazio insufficiente: {space_r:.1f}R"


def _fingerprint(tf: str, d: str, anchor: str) -> str:
    return hashlib.sha1(f"{STRATEGY_VERSION}|{tf}|{d}|{anchor}".encode()).hexdigest()[:20]


def decide(
    ctx: MarketContext,
    tf: str,
    i: int,
    p: StrategyParams,
    rp: RiskParams,
    inst: InstrumentSpec,
    account: AccountState,
    gates: GateInputs,
    radar: RadarCtx | None = None,
) -> Decision:
    S = ctx.states.get(tf)
    if S is None or S.status != "ok" or i < p.min_bars or S.atr[i] is None or S.ema[i] is None:
        ts = S.bars[i].ts if S and 0 <= i < len(S.bars) else datetime.min.replace(tzinfo=UTC)
        return Decision(
            "no_trade", tf, ts, NO_TRADE_TEXT, reasons=["dati insufficienti per l'analisi"]
        )
    ts = S.bars[i].ts
    evals = {d: evaluate_direction(ctx, tf, i, d, p) for d in ("bull", "bear")}
    plans: dict[str, TradePlan | PlanRejection | None] = {}
    totals: dict[str, float] = {}
    for d, ev in evals.items():
        plan = None
        if ev.raw_score >= p.threshold_watch - p.weights["space"] and not ev.vetoes:
            plan = plan_trade(ctx, tf, i, d, ev, rp, inst, p, gates.spread_observed)
        plans[d] = plan
        pts = 0.0
        if isinstance(plan, TradePlan):
            pts, note = space_points(plan.space_r, rp, p.weights)
            ev.confs["space"] = Conf("space", note, pts, p.weights["space"], [f"{tf}:space"])
        elif isinstance(plan, PlanRejection):
            ev.confs["space"] = Conf(
                "space", plan.reason, 0.0, p.weights["space"], [], note="piano scartato"
            )
            if plan.hard:
                ev.vetoes.append(plan.reason)
        totals[d] = round(ev.raw_score, 2)
    scores = {"BUY": totals["bull"], "SELL": totals["bear"]}
    hi, lo = max(totals.values()), min(totals.values())
    if hi >= p.threshold_watch and lo >= p.threshold_watch and (hi - lo) < p.contradiction_margin:
        return Decision(
            "no_trade",
            tf,
            ts,
            NO_TRADE_TEXT,
            scores=scores,
            reasons=[
                f"segnali contraddittori (BUY {totals['bull']:.0f} / SELL {totals['bear']:.0f})"
            ],
        )
    d = "bull" if totals["bull"] >= totals["bear"] else "bear"
    ev, score = evals[d], totals[d]
    radar_info: dict[str, Any] = {}
    if radar is not None and radar.params.enabled:
        # Radar: penalità/blocchi spiegati (nessun bonus: il contesto HTF è già nel punteggio). Si applica alla direzione scelta.
        adj = radar_adjust(radar, d)
        radar_info = {
            "applied": True,
            "points": adj.points,
            "score_before": score,
            "checks": adj.checks,
            "asof": radar.view.get("asof"),
        }
        if adj.points and score >= p.threshold_watch:
            score = round(max(0.0, score + adj.points), 2)
        if score >= p.threshold_watch:
            ev.vetoes.extend(adj.blocks)
            radar_info["blocks"] = adj.blocks
    elif radar is not None:
        radar_info = {
            "applied": False,
            "reason": "Radar disattivato nelle impostazioni",
            "checks": [],
        }
    chosen = plans[d]
    plan = chosen if isinstance(chosen, TradePlan) else None
    expl = [
        f"{c.label} (+{c.points:.0f}/{c.max_points:.0f})" + (f" – {c.note}" if c.note else "")
        for c in ev.confs.values()
        if c.points > 0
    ]
    expl += [
        f"Radar {c['points']:+.0f}: {c['label']} – {c['detail']}"
        for c in radar_info.get("checks", [])
        if c["status"] == "penalty"
    ]
    fams = [f for f, c in ev.confs.items() if c.points > 0]
    base = Decision(
        "no_trade",
        tf,
        ts,
        NO_TRADE_TEXT,
        direction="BUY" if d == "bull" else "SELL",
        score=score,
        level=p.level(score),
        scores=scores,
        confs=ev.confs,
        plan=plan,
        explanation=expl,
        families=fams,
        fingerprint=_fingerprint(tf, d, ev.anchor),
        radar=radar_info,
    )
    if score < p.threshold_watch:
        base.reasons = [
            f"punteggio {score:.0f}/100 sotto la soglia di monitoraggio ({p.threshold_watch:.0f})"
        ]
        base.direction = None
        base.fingerprint = None
        return base
    if ev.vetoes:
        base.kind, base.blocks = "blocked", list(ev.vetoes)
        base.text = "SEGNALE NON EMESSO – " + "; ".join(ev.vetoes)
        return base
    if score < p.min_signal_score or plan is None:
        base.kind = "watch"
        base.text = f"OPPORTUNITÀ DA MONITORARE – punteggio {score:.0f}/100"
        base.reasons = (
            [f"punteggio {score:.0f} < soglia operativa {p.min_signal_score:.0f}"]
            if plan
            else ["piano di rischio non disponibile"]
        )
        return base
    g = check_gates(plan, rp, account, gates, S.atr[i])  # type: ignore[arg-type]
    base.warnings = g.warnings
    if g.blocks:
        base.kind, base.blocks = "blocked", g.blocks
        base.text = "SEGNALE NON EMESSO – " + "; ".join(g.blocks)
        return base
    base.kind = "signal"
    base.text = f"SEGNALE {base.direction} – confluenza {score:.0f}/100"
    return base
