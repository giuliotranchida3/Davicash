"""Correzioni del punteggio dal Radar: ogni controllo è spiegato e registrato. Mai bonus per informazioni già contate.

Esito di un controllo: ok | penalty | block | info | n/d (dato non disponibile: nessun effetto, dichiarato).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from davicash.radar.bias import alignment_for
from davicash.radar.correlation import supports
from davicash.radar.levels import target_side_levels
from davicash.trading.params import RadarParams

MAX_PENALTY = 30.0  # tetto alla somma delle penalità


@dataclass
class RadarCtx:
    view: dict[str, Any]
    params: RadarParams


@dataclass
class RadarAdjust:
    points: float = 0.0  # <= 0
    blocks: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checks: list[dict[str, Any]] = field(default_factory=list)

    def add(self, id_: str, label: str, status: str, detail: str, points: float = 0.0) -> None:
        self.checks.append(
            {
                "id": id_,
                "label": label,
                "status": status,
                "points": -abs(points) if status == "penalty" else 0.0,
                "detail": detail,
            }
        )
        if status == "penalty":
            self.points -= abs(points)
        elif status == "block":
            self.blocks.append(f"{label}: {detail}")


def radar_adjust(rc: RadarCtx, direction: str) -> RadarAdjust:
    """`direction`: 'bull' | 'bear'. Restituisce penalità (punti sottratti), eventuali blocchi e l'elenco dei controlli."""
    v, p, bull = rc.view, rc.params, direction == "bull"
    out = RadarAdjust()
    # --- A: sessione / Killzone ---
    s = v["sessions"]
    names = {"tokyo": "Tokyo", "london": "Londra", "newyork": "New York"}
    act = ", ".join(names[k] for k in s["active"]) or "nessuna"
    if p.session_filter and not s["active"]:
        out.add(
            "session",
            "Sessione",
            "block",
            f"nessuna sessione abilitata attiva (filtro attivo; sessioni attive: {act})",
        )
    elif s.get("post_killzone"):
        out.add(
            "session",
            "Sessione",
            "penalty",
            f"dopo la Killzone ({s['minutes_since_killzone_end']} min dalla fine; sessioni: {act})",
            p.post_kz_penalty,
        )
    else:
        kz = ", ".join(names[k] for k in s["killzone_active"])
        out.add("session", "Sessione", "ok", f"attiva: {act}" + (f" · Killzone {kz}" if kz else ""))
    # --- D: volatilità ---
    vol = v["vol"]
    if not vol.get("available"):
        out.add("volatility", "Volatilità", "n/d", vol.get("reason", "non disponibile"))
    else:
        det = f"ATR M15 {vol['atr']:.2f}, percentile {vol['percentile']:.0f} ({vol['label']})"
        if vol["class"] == "extreme":
            out.add(
                "volatility",
                "Volatilità",
                "block" if p.vol_extreme_block else "penalty",
                det,
                p.vol_extreme_penalty,
            )
        elif vol["class"] == "low":
            out.add(
                "volatility",
                "Volatilità",
                "penalty",
                det + ": movimento poco probabile",
                p.vol_low_penalty,
            )
        else:
            out.add("volatility", "Volatilità", "ok", det)
    # --- C: bias multi-timeframe (solo penalità: il contesto HTF è già nel punteggio) ---
    b = v["bias"]
    al = alignment_for(b, direction)
    if al is None:
        out.add("bias", "Bias MTF", "n/d", b.get("reason", "non disponibile"))
    else:
        det = (
            "; ".join(f"{r['tf']} {r['label']}" for r in b["tfs"] if r["bias"])
            + f" → concordi con il segnale {al:.0%}"
        )
        if al < p.bias_min_alignment:
            out.add("bias", "Bias MTF", "penalty", det, p.bias_penalty)
        else:
            out.add("bias", "Bias MTF", "ok", det)
    # --- C: liquidità HTF già consumata sul lato del target ---
    lv = v["levels"]
    tl = target_side_levels(lv, bull)
    if not lv.get("available") or not tl:
        out.add(
            "liquidity", "Liquidità HTF", "n/d", lv.get("reason") or "nessun livello disponibile"
        )
    else:
        price = v.get("price")
        ahead = (
            [x for x in tl if (x["price"] > price if bull else x["price"] < price)]
            if price is not None
            else []
        )
        live = [x for x in ahead if not x["consumed"]]
        if not ahead or not live:
            names_ = ", ".join(f"{x['key']} {x['price']:.2f}" for x in tl)
            out.add(
                "liquidity",
                "Liquidità HTF",
                "penalty",
                f"nessun livello intatto davanti al prezzo (già consumati o superati: {names_})",
                p.levels_consumed_penalty,
            )
        else:
            nearest = min(live, key=lambda x: abs(x["price"] - price))
            out.add(
                "liquidity",
                "Liquidità HTF",
                "ok",
                f"obiettivo intatto: {nearest['key']} {nearest['price']:.2f} ({abs(nearest['distance_atr'] or 0):.1f} ATR)",
            )
    # --- E: DXY / US10Y ---
    m = v["macro"]
    if not p.macro_enabled:
        out.add("macro", "DXY/US10Y", "info", "controllo disattivato nelle impostazioni")
    else:
        parts, contrary = [], 0
        for key in ("dxy", "us10y"):
            mv = m.get(key) if isinstance(m, dict) else None
            if not mv or not mv.get("available"):
                parts.append(f"{key.upper()} n/d")
                continue
            sup = supports(mv, bull)
            parts.append(
                f"{mv['name']}: {mv.get('detail', '')}"
                + ("" if sup is None else " → favorevole" if sup == "support" else " → contrario")
            )
            if sup == "contrary" and mv.get("status") == "divergence":
                contrary += 1
        if contrary:
            out.add(
                "macro", "DXY/US10Y", "penalty", "; ".join(parts), p.macro_div_penalty * contrary
            )
        elif all("n/d" in x for x in parts):
            out.add(
                "macro", "DXY/US10Y", "n/d", "fonti non collegate: nessun effetto sul punteggio"
            )
        else:
            out.add("macro", "DXY/US10Y", "ok", "; ".join(parts))
    # --- E: slippage (solo avviso) ---
    sl = v["slippage"]
    atr = (v.get("vol") or {}).get("atr")
    if sl.get("available") and atr and sl["mean"] > p.slippage_warn_atr * atr:
        out.warnings.append(
            f"slippage medio {'simulato' if sl['source'] == 'simulated' else 'reale'} {sl['mean']:.2f} oltre il {p.slippage_warn_atr:.0%} dell'ATR"
        )
        out.add("slippage", "Slippage", "info", out.warnings[-1])
    else:
        out.add(
            "slippage",
            "Slippage",
            "ok" if sl.get("available") else "n/d",
            "nessun dato" if not sl.get("available") else f"medio {sl['mean']:.2f} ({sl['state']})",
        )
    out.points = max(out.points, -MAX_PENALTY)
    return out
