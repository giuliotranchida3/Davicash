"""Testi delle notifiche Telegram (testo semplice, niente markup: nessun problema di escaping)."""

from __future__ import annotations

from typing import Any

STATUS_IT = {
    "pending": "IN ATTESA DI INGRESSO",
    "open": "INGRESSO RAGGIUNTO",
    "tp1": "TP1 RAGGIUNTO",
    "tp2": "TP2 RAGGIUNTO",
    "closed_tp3": "TP3 RAGGIUNTO – CHIUSO",
    "closed_sl": "STOP LOSS RAGGIUNTO",
    "closed_be": "CHIUSO A PAREGGIO",
    "cancelled": "SEGNALE ANNULLATO",
    "expired": "SEGNALE SCADUTO",
    "invalidated": "SEGNALE INVALIDATO",
    "liquidity_consumed": "LIQUIDITÀ CONSUMATA – SEGNALE ANNULLATO",
}
MODE_IT = {
    "paper": "PAPER TRADING (simulazione, nessun ordine reale)",
    "analysis": "ANALYSIS (solo analisi)",
}


def _px(v: Any) -> str:
    return f"{float(v):.2f}"


def signal_text(
    s: dict[str, Any],
    status: str = "pending",
    mode: str = "paper",
    header: str = "DAVICASH – GOLD SIGNAL",
) -> str:
    bullets = "\n".join(f"• {e}" for e in s["explanation"])
    return (
        f"{header}\n\nDIREZIONE: {s['direction']}\n\nXAU/USD\n\nENTRY: {_px(s['entry'])}"
        f" ({'limit' if s['entry_type'] == 'limit' else 'a mercato'})\n\nSTOP LOSS: {_px(s['sl'])}\n\n"
        f"TP1: {_px(s['tp1'])}\nTP2: {_px(s['tp2'])}\nTP3: {_px(s['tp3'])}\n\nTIMEFRAME: {s['timeframe']}\n\n"
        f"CONFLUENZA: {float(s['score']):.0f}/100\n\nCONFERME:\n{bullets}\n\n"
        f"RISCHIO: {float(s['risk_pct']):.2f}% (lotti {float(s['lots']):g})\n\n"
        f"STATO: {STATUS_IT.get(status, status.upper())}.\n\nMODALITÀ: {MODE_IT.get(mode, mode)}\n"
        "Lo stop non garantisce la perdita massima (gap/slippage)."
    )


def approaching_text(s: dict[str, Any], price: float, dist_atr: float) -> str:
    return (
        f"DAVICASH – SEGNALE IN AVVICINAMENTO\n\n{s['direction']} XAU/USD {s['timeframe']}\n"
        f"Prezzo {price:.2f} a {dist_atr:.2f} ATR dall'ingresso {_px(s['entry'])}\n"
        f"SL {_px(s['sl'])} · TP1 {_px(s['tp1'])}\nConfluenza {float(s['score']):.0f}/100"
    )


def event_text(
    s: dict[str, Any], kind: str, price: float | None, pnl: float | None = None, note: str = ""
) -> str:
    title = {
        "entry": "INGRESSO RAGGIUNTO",
        "tp1": "TP1 RAGGIUNTO",
        "tp2": "TP2 RAGGIUNTO",
        "tp3": "TP3 RAGGIUNTO",
        "sl": "STOP LOSS RAGGIUNTO",
        "be": "CHIUSO A PAREGGIO",
        "cancelled": "SEGNALE ANNULLATO",
        "expired": "SEGNALE SCADUTO",
        "invalidated": "SEGNALE INVALIDATO",
        "liquidity_consumed": "LIQUIDITÀ CONSUMATA – SEGNALE ANNULLATO",
    }.get(kind, kind.upper())
    t = f"DAVICASH – {title}\n\n{s['direction']} XAU/USD {s['timeframe']}"
    if price is not None:
        t += f"\nPrezzo: {price:.2f}"
    if pnl is not None:
        t += f"\nRisultato simulato: {pnl:+.2f}"
    if note:
        t += f"\nNota: {note}"
    return t + f"\nSegnale #{s['id']} · confluenza {float(s['score']):.0f}/100"


def structure_text(tf: str, kind: str, direction: str, price: float, ts: str) -> str:
    nome = "CHoCH" if "choch" in kind else "BOS"
    return (
        f"DAVICASH – CAMBIO DI STRUTTURA\n\nXAU/USD {tf}\n{nome} {'RIALZISTA' if direction == 'bull' else 'RIBASSISTA'}"
        f" confermato a {price:.2f}\nCandela: {ts}\n(Evento tecnico, non è un segnale operativo)"
    )


def volatility_text(tf: str, range_atr: float, price: float) -> str:
    return (
        f"DAVICASH – VOLATILITÀ ANOMALA\n\nXAU/USD {tf}\nRange della candela {range_atr:.1f} ATR · prezzo {price:.2f}\n"
        "Cautela: stop e spread possono essere meno affidabili."
    )


def news_text(
    title: str,
    impact: str,
    when_utc: str,
    minutes: int,
    source: str,
    status: str,
    forecast: str | None,
    previous: str | None,
    blackout: bool,
) -> str:
    t = (
        f"DAVICASH – NOTIZIA ECONOMICA ({impact.upper()})\n\n{title}\nOrario: {when_utc} UTC (tra {minutes} min)\n"
        f"Previsto: {forecast or 'n/d'} · Precedente: {previous or 'n/d'}\nFonte: {source} ({'confermata' if status == 'confirmed' else 'INDISCREZIONE non confermata'})"
    )
    return t + ("\nNuovi segnali sospesi durante la finestra." if blackout else "")


def breaker_text(day: str, loss: float, limit: float, pct: float) -> str:
    return (
        "DAVICASH – CIRCUIT BREAKER ATTIVATO\n\n"
        f"Perdita realizzata nella giornata di trading {day}: {loss:.2f} (limite {limit:.2f}, {pct:.0f}% usato).\n"
        "Nuovi segnali e nuove aperture BLOCCATI fino alla prossima giornata di trading. "
        "Le posizioni già aperte non vengono chiuse indiscriminatamente: seguono i loro stop e target.\n"
        "Modalità: PAPER (simulazione, nessun ordine reale)"
    )


def connection_text(problem: bool, detail: str) -> str:
    return (
        (
            "DAVICASH – PROBLEMA DI CONNESSIONE\n\n"
            if problem
            else "DAVICASH – CONNESSIONE RIPRISTINATA\n\n"
        )
        + detail
        + ("\nNuovi segnali sospesi finché i dati non sono affidabili." if problem else "")
    )
