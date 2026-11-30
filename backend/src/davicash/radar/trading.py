"""Radar F/H: costi, circuit breaker ed escursioni (MAE/MFE). Moduli puri.

Tutti i numeri derivano dalle operazioni PAPER (simulate) e dalla configurazione: nulla è presentato come dato del broker."""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any

from davicash.analysis.sessions import WEEKDAYS_IT, session_label
from davicash.trading.params import InstrumentSpec, RiskParams, SimParams

# ---------------------------------------------------------------- F: circuit breaker
WARN_AT = 0.5  # quota del limite giornaliero oltre la quale lo stato diventa «attenzione»


def breaker_state(realized_pnl_today: float, risk: RiskParams) -> dict[str, Any]:
    """Limite di perdita giornaliero. Perdita = P&L REALIZZATO della giornata di trading (non il fluttuante).

    Attivo quando la perdita raggiunge il limite: blocca nuovi segnali e nuove aperture; le posizioni già aperte NON
    vengono chiuse indiscriminatamente (seguono le loro regole di stop/target)."""
    limit = risk.capital * risk.daily_loss_limit_pct / 100
    loss = max(0.0, -realized_pnl_today)
    used = loss / limit if limit > 0 else 0.0
    tripped = realized_pnl_today <= -limit
    state = "tripped" if tripped else "warning" if used >= WARN_AT else "ok"
    return {
        "limit": round(limit, 2),
        "limit_pct": risk.daily_loss_limit_pct,
        "loss": round(loss, 2),
        "pct_used": round(100 * used, 1),
        "state": state,
        "label": "CIRCUIT BREAKER ATTIVATO"
        if tripped
        else "ATTENZIONE: oltre metà del limite"
        if state == "warning"
        else "Regolare",
        "basis": "P&L realizzato della giornata di trading (rollover 17:00 New York)",
        "effect": "nuovi segnali e nuove aperture bloccati; le posizioni già aperte non vengono chiuse indiscriminatamente",
    }


# ---------------------------------------------------------------- F: costi
def cost_view(
    sim: SimParams, risk: RiskParams, inst: InstrumentSpec, spread: dict[str, Any] | None
) -> dict[str, Any]:
    """Costi per 1,00 lotto. Commissione: valore IMPOSTATO dall'utente (il broker non è collegato): mai spacciato per reale."""
    units = inst.contract_size * inst.usd_to_account
    cur = inst.account_ccy
    comm_side = sim.commission_per_lot
    obs = (
        spread.get("current")
        if spread and spread.get("state") not in (None, "unavailable")
        else None
    )
    spread_usd = obs["usd"] if obs else sim.spread
    spread_src = (
        "osservato (bid/ask del provider)" if obs else "assunto (nessuna quotazione bid/ask)"
    )
    spread_cost = spread_usd * units
    return {
        "currency": cur,
        "per_lot": {
            "commission_per_side": comm_side,
            "commission_round_turn": 2 * comm_side,
            "spread_usd": spread_usd,
            "spread_cost": round(spread_cost, 2),
            "total_round_turn": round(2 * comm_side + spread_cost, 2),
        },
        "swap": {
            "long_per_night": sim.swap_long_per_lot_night,
            "short_per_night": sim.swap_short_per_lot_night,
            "source": "impostato dall'utente",
        },
        "sources": {
            "commission": "impostata dall'utente nelle impostazioni (non ricavata dal broker)"
            if comm_side
            else "nessuna commissione configurata: costi non inclusi",
            "spread": spread_src,
            "other_costs": "n/d: non disponibili finché il broker non è collegato",
        },
        "broker_connected": False,
        "tp_split": list(risk.tp_split),
        "breakeven_after_tp1": risk.breakeven_after_tp1,
        "breakeven_net": risk.breakeven_net,
        "breakeven_note": (
            "dopo TP1 lo stop va a pareggio NETTO: coperte le commissioni dei lotti rimasti (swap esclusi)"
            if risk.breakeven_after_tp1 and risk.breakeven_net and comm_side
            else "dopo TP1 lo stop va al prezzo di ingresso (nessuna commissione da coprire)"
            if risk.breakeven_after_tp1
            else "break-even automatico disattivato"
        ),
        "contract": {"name": inst.name, "contract_size": inst.contract_size},
    }


# ---------------------------------------------------------------- H: MAE / MFE
BINS = [(0.0, 0.5), (0.5, 1.0), (1.0, 1.5), (1.5, 2.0), (2.0, 3.0), (3.0, None)]


def _bin_label(lo: float, hi: float | None) -> str:
    return f"{lo:g}–{hi:g}R" if hi is not None else f"≥{lo:g}R"


def _dist(vals: list[float]) -> dict[str, Any]:
    out = []
    for lo, hi in BINS:
        n = sum(1 for v in vals if v >= lo and (hi is None or v < hi))
        out.append(
            {
                "label": _bin_label(lo, hi),
                "n": n,
                "pct": round(100 * n / len(vals), 1) if vals else 0.0,
            }
        )
    return {
        "n": len(vals),
        "max": round(max(vals), 3) if vals else None,
        "mean": round(sum(vals) / len(vals), 3) if vals else None,
        "median": round(median(vals), 3) if vals else None,
        "histogram": out,
    }


def excursion_record(sig: dict[str, Any]) -> dict[str, Any] | None:
    """Da un segnale chiuso ed eseguito (dict con result/plan/…): None se mancano le escursioni (segnali precedenti)."""
    res = sig.get("result") or {}
    if res.get("mfe") is None or res.get("mae") is None or not res.get("risk_dist"):
        return None
    opened: datetime | None = sig.get("opened_ts")
    rd = float(res["risk_dist"])
    return {
        "id": sig["id"],
        "mfe_r": float(res["mfe"]) / rd,
        "mae_r": float(res["mae"]) / rd,
        "mfe": float(res["mfe"]),
        "mae": float(res["mae"]),
        "direction": sig["direction"],
        "tf": sig["timeframe"],
        "strategy": sig["strategy_version"],
        "session": session_label(opened) if opened else "n/d",
        "weekday": WEEKDAYS_IT[opened.weekday()] if opened else "n/d",
        "status": sig["status"],
    }


def excursion_stats(records: list[dict[str, Any]], **filters: str | None) -> dict[str, Any]:
    """MFE/MAE in multipli del rischio iniziale (R), con filtri per sessione, giorno, strategia, direzione e timeframe."""
    rows = [r for r in records if all(v is None or r[k] == v for k, v in filters.items())]
    return {
        "trades": len(rows),
        "filters": {k: v for k, v in filters.items() if v is not None},
        "mfe": _dist([r["mfe_r"] for r in rows]),
        "mae": _dist([r["mae_r"] for r in rows]),
        "basis": "operazioni PAPER simulate (prezzo bid/ask simulato su candele reali): non sono operazioni reali",
        "unit": "R = rischio iniziale (distanza ingresso-stop)",
        "options": {
            "session": sorted({r["session"] for r in records}),
            "weekday": sorted({r["weekday"] for r in records}),
            "strategy": sorted({r["strategy"] for r in records}),
            "direction": sorted({r["direction"] for r in records}),
            "tf": sorted({r["tf"] for r in records}),
        },
    }
