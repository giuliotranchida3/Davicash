# Sessioni di mercato, Killzone e aperture (LIVE CHRONO)

Codice puro: `backend/src/davicash/analysis/sessions.py` (nessun DB/rete). API: `GET /analysis/sessions`, `GET /analysis/institutional` (`api/analysis.py`). Grafico: `web/chart.js` (`drawSessions`), pulsante e pannelli: `web/pages1.js` (pagina LIVE).

## Cosa sono (e cosa NO)
Sono **fasce orarie convenzionali** nei fusi dei rispettivi mercati. Dicono *quando* operano di solito Tokyo, Londra e New York, **non** cosa fanno: non sono flussi di ordini né dati sui grandi operatori.

## Orari (ora locale del mercato, ora legale automatica via `zoneinfo`)
| Sessione | Orario | Killzone (prime ore) | Apertura del mercato |
|---|---|---|---|
| TOKYO / ASIA | 09:00-18:00 Asia/Tokyo | 09:00-11:00 | 09:00 (TSE) |
| LONDRA | 08:00-17:00 Europe/London | 08:00-11:00 | 08:00 (LSE) = «mercato europeo» |
| NEW YORK | 08:00-17:00 America/New_York | 08:00-11:00 | 09:30 (NYSE) = «mercato americano» |

- **Overlap Londra/New York** = intersezione degli intervalli UTC reali. La durata cambia: 4 h in inverno, **5 h** nelle settimane in cui gli USA sono già in ora legale e il Regno Unito no (marzo), 4 h dopo (testato con le date del 2026).
- **Midnight Open** = prezzo di apertura delle 00:00 New York. **Apertura giornaliera** = 17:00 New York (rollover, come le candele D1). **Apertura settimanale** = domenica 17:00 New York.
- Sessioni solo nei giorni feriali locali. Le **Killzone** sono le prime ore di ogni sessione: punto di partenza ragionato, **non validato** (vanno verificate con il backtest). Orari e Killzone sono costanti nel modulo; renderli configurabili arriva con il Radar (modulo A).

## Dati
Massimo, minimo e range di ogni sessione e i prezzi delle aperture sono **osservati dalle candele reali salvate** (M5 fino a 5 giorni, M15 oltre). Senza candele i campi sono `None` («n/d»), mai inventati. `coverage` indica la parte di sessione coperta da dati; una sessione in corso è marcata «in corso (parziale)».

## Sul grafico
Fasce colorate (Tokyo blu, Londra oro, New York verde), linee verticali di inizio/fine, etichette con giorno e orario locale (accorciate in base allo spazio), massimo/minimo di sessione tratteggiati, strisce Killzone in basso, overlap, sigle di apertura (TSE/LSE/NYSE), linee Midnight/giornaliera/settimanale. Disponibile fino a **H4**; su D1 non è disegnato.

## Comando
Pulsante **Sessioni: ON/OFF** sopra il grafico LIVE: agisce **subito** (nessun ricaricamento; spegnendo il grafico torna identico), la scelta resta salvata nel browser. Attivo = pannello con sessione attiva, Killzone attiva, overlap, tabella max/min/range e aperture con distanza dal prezzo.

## Flussi istituzionali
La scheda mostra **solo dati verificabili**: il COT settimanale della CFTC (oro COMEX), per categoria di operatore (Managed Money, Swap Dealers, ecc.), con posizione netta, variazione settimanale, data del report e fonte. «NET LONG/SHORT» descrive una **posizione**, non un'operazione BUY/SELL. Elenca esplicitamente cosa **non** è disponibile: ordini di singole banche, flussi intraday/transazioni, volume COMEX intraday. Senza COT scaricato lo dichiara.

## Test
`tests/test_sessions.py` (14: orari, ora legale Londra/New York/Tokyo, overlap, max/min/range, dati mancanti, sessione in corso, aperture), `tests/test_api_sessions.py` (3), `e2e/sessions.e2e.js` (25 controlli su telefono, con candele sintetiche dichiarate).
