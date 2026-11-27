"""Slippage: richiesto vs eseguito, medio/massimo e per sessione. Modulo puro.

In PAPER lo slippage è un MODELLO (`kind="simulated"`), mai presentato come reale. Lo slippage reale si misurerà solo con
il broker collegato (`kind="real"`): finché non ci sono dati reali lo stato lo dichiara. Positivo = peggiore del richiesto."""

from __future__ import annotations

from typing import Any


def signed(direction: str, requested: float, executed: float, kind: str) -> float:
    """Slippage con segno: positivo = eseguito PEGGIO del richiesto. `kind`: 'entry' | 'stop'."""
    buy = direction == "BUY"
    if kind == "entry":
        return (executed - requested) if buy else (requested - executed)
    return (
        (requested - executed) if buy else (executed - requested)
    )  # uscita a stop: vendere più in basso è peggio


def slippage_stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    """records: {ts, session, direction, kind('entry'|'stop'), requested, executed, source('simulated'|'real')}"""
    if not records:
        return {
            "available": False,
            "count": 0,
            "state": "nessun dato",
            "source": "simulated",
            "note": "Nessuna operazione eseguita da cui misurare lo slippage. Quello reale richiede il broker collegato.",
        }
    rows = []
    for r in records:
        s = signed(r["direction"], r["requested"], r["executed"], r["kind"])
        rows.append({**r, "slippage": round(s, 5)})
    vals = [r["slippage"] for r in rows]
    by: dict[str, list[float]] = {}
    for r in rows:
        by.setdefault(r["session"], []).append(r["slippage"])
    real = [r for r in rows if r["source"] == "real"]
    return {
        "available": True,
        "count": len(rows),
        "mean": round(sum(vals) / len(vals), 5),
        "max": max(vals),
        "worst": max(rows, key=lambda r: r["slippage"]),
        "by_session": {
            k: {"n": len(v), "mean": round(sum(v) / len(v), 5), "max": max(v)}
            for k, v in sorted(by.items())
        },
        "source": "real" if real and len(real) == len(rows) else "simulated",
        "state": "dati reali"
        if real and len(real) == len(rows)
        else "SIMULATO (modello PAPER): non è slippage reale",
        "note": "Lo slippage reale sarà misurato quando il broker sarà collegato.",
        "recent": rows[-10:],
    }
