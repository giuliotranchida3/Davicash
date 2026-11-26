# Motore di analisi tecnica (Fase 3)

Moduli puri in `backend/src/davicash/analysis/` (nessun DB/rete). Parametri in `params.py` (versione `ta-1`, salvata su ogni evento).
Gli **eventi** sono fatti tecnici verificabili, non segnali di trading: i segnali BUY/SELL con entry/SL/TP arrivano nella Fase 4.

## Garanzie
- **Solo candele chiuse**; ogni evento ha il `timeframe` e il `ts` della candela che lo conferma.
- **Nessun lookahead / repaint**: gli eventi alla barra *i* dipendono solo dalle barre ≤ *i* (verificato da test su prefissi).
- **Idempotente**: chiave unica `(symbol, timeframe, ts, kind)`; rilanciare l'analisi non crea duplicati.
- **Dati insufficienti = nessun evento**: sotto 60 barre il timeframe è `insufficient_data` (visibile in dashboard). D1 richiede ≥60 giorni di storico (`BACKFILL_DAYS=90`).
- Limite noto: l'EMA parte da un seme SMA su finestra di 600 barre; i valori sulle prime ~100 barre di finestra non sono salvati come eventi live (si salvano solo le ultime 20 barre; `--history` salva tutta la finestra dopo il warm-up).

## EMA 21 (solo chiusure)
Buffer = 0.10 × ATR(14). Tolleranza retest = 0.25 × ATR.
| Evento | Regola |
|---|---|
| `close_above_ema` / `close_below_ema` | la chiusura passa dal lato opposto (o sulla media) al lato sopra/sotto |
| `ema_break_bull` / `_bear` | chiusura oltre EMA ± buffer **e** le 2 chiusure precedenti dal lato opposto. Un tocco/ombra intrabar non basta |
| `false_breakout_bull` / `_bear` | entro 3 barre dal breakout la chiusura rientra oltre l'EMA di almeno il buffer dal lato opposto |
| `retest_bull` / `_bear` | dopo un breakout *confermato* (sopravvissuto 3 barre), barra che tocca EMA ± tolleranza e **chiude** dal lato del breakout; una volta per breakout, entro 30 barre |
| distanza dalla media | nello snapshot per timeframe: assoluta, % e in ATR |

## Candele giapponesi
range = h−l, corpo = |c−o|. Contesto = movimento delle chiusure nelle 3 barre precedenti ≥ 0.5 ATR.
- **Doji**: corpo ≤ 10% del range, range ≥ 0.3 ATR.
- **Hammer**: contesto ribassista; ombra inf. ≥ 2×corpo; ombra sup. ≤ 10% range; corpo ≥ 5% range; range ≥ 0.5 ATR. **Shooting star**: speculare.
- **Bullish/Bearish engulfing**: candele opposte, corpo corrente > precedente e ≥ 0.3 ATR, e il corpo corrente copre quello precedente (open/close), con contesto opposto.
- **Morning/Evening star**: B1 corpo ≥ 60% range e ≥ 0.5 ATR; B2 corpo ≤ 30% di B1 e sul lato opposto della chiusura di B1; B3 con corpo ≥ 0.4 ATR che chiude oltre il punto medio di B1; contesto prima di B1.
Soglie di confine coperte da test (un tick sotto/sopra la soglia cambia l'esito).

## Struttura di mercato
Swing = fractal con disuguaglianze **strette** (massimi uguali non sono swing), n = 3 (M1, M5), 2 (M15…D1), confermato n barre dopo.
Etichette `HH/LH/EH` e `HL/LL/EL` (E = uguale). Trend: uptrend (HH+HL), downtrend (LH+LL), altrimenti consolidation; `undefined` finché mancano 2+2 swing.
`bos`: chiusura oltre l'ultimo swing a favore/neutro; `reversal`: chiusura oltre l'ultimo swing contro il trend (stato `reversal_bull/bear` finché i nuovi swing non ricalcolano il trend). Ogni livello si rompe una volta sola.

## Persistenza e uso
Tabelle `analysis_events` e `analysis_snapshots` (migrazione 0003). Il processo `engine` esegue l'analisi su tutti i timeframe a ogni nuova M1 chiusa.
- API: `GET /analysis/snapshot`, `GET /analysis/events?timeframe=&category=&limit=` (stesso `DASHBOARD_TOKEN`).
- CLI: `python -m davicash.analysis.run [--history] [--window N]`.
- Dashboard: tabella per timeframe (trend, lato EMA, distanza in ATR) + ultimi eventi, aggiornati via WebSocket.

## Test (backend/tests/test_ta_*.py)
EMA/ATR verificati con valori calcolati a mano e con pandas (dopo convergenza); ogni pattern con casi positivi e al limite; eventi EMA su sequenze controllate (breakout reale, ombra intrabar, dentro il buffer, falso breakout, retest unico) con simmetria bull/bear; struttura su percorsi con swing noti; no-lookahead e determinismo su random walk sintetico (seed fisso); persistenza idempotente su Postgres. Tutte le serie nei test sono **sintetiche e dichiarate tali**.
