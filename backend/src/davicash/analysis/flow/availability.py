"""Matrice di disponibilità: per ogni indicatore dice cosa è davvero possibile con i dati attuali.

Stati: available (dato osservato) | estimated (stima da dati disponibili) | unavailable (dato assente).
Il volume dei provider spot/CFD è volume TICK; il volume centralizzato dei futures COMEX (GC) NON è disponibile.
"""

from __future__ import annotations

from typing import Any


def availability(
    volume_available: bool, has_bid_ask: bool, cot_loaded: bool, source: str
) -> list[dict[str, Any]]:
    vol_note = f"volume TICK del provider '{source}' (spot/CFD), non volume COMEX"
    no_vol = f"il provider '{source}' non fornisce volume per XAU/USD"
    est_vol = "tick_volume" if volume_available else "price_action"

    def row(
        id_: str, name: str, status: str, kind: str, note: str, requires: str = ""
    ) -> dict[str, Any]:
        return {
            "id": id_,
            "name": name,
            "status": status,
            "kind": kind,
            "note": note,
            "requires": requires,
        }

    return [
        row(
            "volume",
            "Volume",
            "available" if volume_available else "unavailable",
            "observed",
            vol_note if volume_available else no_vol,
            "" if volume_available else "provider con volume tick (es. OANDA) o futures COMEX",
        ),
        row(
            "volume_delta",
            "Volume Delta",
            "estimated" if volume_available else "unavailable",
            "estimate",
            "stima volume x posizione della chiusura nel range (non è delta reale)"
            if volume_available
            else no_vol,
            "trade con lato aggressore (tape) o bid/ask per tick",
        ),
        row(
            "cvd",
            "Cumulative Volume Delta",
            "estimated" if volume_available else "unavailable",
            "estimate",
            "somma del delta stimato sulla finestra" if volume_available else no_vol,
            "come Volume Delta",
        ),
        row(
            "open_interest",
            "Open Interest",
            "available" if cot_loaded else "unavailable",
            "observed",
            "solo settimanale, futures COMEX oro, da report COT (martedì, pubblicato venerdì); nessun OI intraday"
            if cot_loaded
            else "report COT non ancora caricato",
            "OI intraday: dati futures COMEX (CME/provider a pagamento)",
        ),
        row(
            "footprint",
            "Footprint Chart",
            "unavailable",
            "observed",
            "richiede singole transazioni con prezzo, quantità e lato",
            "tape/trade feed futures COMEX o spot con trade",
        ),
        row(
            "bid_ask_imbalance",
            "Bid/Ask Imbalance",
            "unavailable",
            "observed",
            "richiede dimensioni sul book (depth) o volume per lato"
            + ("; il provider offre solo prezzi bid/ask, non quantità" if has_bid_ask else ""),
            "market depth / order book (futures COMEX)",
        ),
        row(
            "volume_profile",
            "Volume Profile",
            "estimated",
            "estimate",
            f"distribuzione stimata del {'volume tick' if volume_available else 'tempo (time-at-price)'} "
            "uniforme dentro ogni barra",
            "prezzi delle transazioni per profilo esatto",
        ),
        row(
            "poc",
            "Point of Control",
            "estimated",
            "interpretation",
            f"massimo del profilo ({est_vol})",
        ),
        row(
            "hvn",
            "High Volume Nodes",
            "estimated",
            "interpretation",
            f"massimi locali del profilo ({est_vol})",
        ),
        row(
            "lvn",
            "Low Volume Nodes",
            "estimated",
            "interpretation",
            f"valli tra HVN del profilo ({est_vol})",
        ),
        row(
            "pressure",
            "Pressione buy/sell, bolle",
            "estimated",
            "interpretation",
            "quota buy/sell stimata dalla posizione della chiusura nel range; dimensione = "
            + ("volume tick" if volume_available else "range/ATR (nessun volume disponibile)"),
        ),
        row(
            "accum_distr",
            "Accumulazione/Distribuzione",
            "estimated",
            "interpretation",
            "regola algoritmica su consolidamento + flusso stimato; non identifica operatori",
        ),
        row(
            "cot",
            "COT Report",
            "available" if cot_loaded else "unavailable",
            "observed",
            "posizioni per categoria su futures COMEX oro; dato settimanale con ritardo",
        ),
    ]
