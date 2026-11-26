"""Direzione generale del mercato: regola deterministica sui timeframe analizzati (trend SMC + lato EMA 21)."""

from __future__ import annotations

from typing import Any

TFS = ("M15", "H1", "H4", "D1")


def general_direction(snapshots: dict[str, Any]) -> dict[str, Any]:
    score, used = 0, 0
    detail: dict[str, Any] = {}
    for tf in TFS:
        s = snapshots.get(tf)
        if not s or s.get("status") != "ok":
            detail[tf] = "dati insufficienti"
            continue
        trend = (s.get("smc") or {}).get("trend")
        side = s.get("side")
        pts = (1 if trend == "bull" else -1 if trend == "bear" else 0) + (
            1 if side == "above" else -1 if side == "below" else 0
        )
        score += pts
        used += 1
        detail[tf] = {"trend": trend, "ema_side": side, "points": pts}
    if used == 0:
        label = "unknown"
    elif score >= 3:
        label = "bull"
    elif score <= -3:
        label = "bear"
    else:
        label = "mixed"
    return {
        "direction": label,
        "score": score,
        "timeframes_used": used,
        "detail": detail,
        "rule": "somma di (+1 trend SMC rialzista, +1 prezzo sopra EMA21; opposti -1) su M15/H1/H4/D1; ±3 = direzione",
    }
