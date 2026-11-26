# DAVICASH – Rapporto di rilascio

**Stato: NON dichiarato operativo.** Il codice è completo e ampiamente testato, ma il sistema non è mai stato eseguito end-to-end con un feed di prezzi reale, con Docker, con Telegram reale né su un VPS. Finché non si eseguono i passi della sezione 4, DAVICASH è «pronto per il collaudo», non «pronto per l'uso».

## 1. Funzionalità verificate (test automatici eseguiti)
**256 test pytest passano** su Postgres 16 reale; `ruff` e `mypy --strict` senza errori; dashboard verificata in Chromium (viewport iPhone) con un test end-to-end che attraversa le 9 pagine e usa i pulsanti principali.

| Area | Cosa è stato verificato | Come |
|---|---|---|
| Analisi tecnica | EMA 21 (break/falso breakout/retest), 7 pattern, struttura, 6 timeframe; **nessun lookahead** | valori a mano, confronto con pandas, test su prefissi |
| SMC | BOS/CHoCH (confermati/non/falsi), FVG, EQH/EQL, sweep, Order Block con stati | scenari con risultati derivati a mano, casi al limite |
| Flussi | volume/delta/CVD **stimati**, profile/POC/HVN/LVN, pressione, matrice di disponibilità | test unitari, no-lookahead |
| **Segnali** | punteggio per famiglie, nessun doppio conteggio, soglie, veto, fingerprint, «NESSUNA OPERAZIONE», determinismo | 45+ test, punteggio 95 calcolato a mano |
| **Rischio** | SL oltre l'invalidazione (mai stretto), TP strutturali, spazio, dimensione per difetto, broker/valuta, tutte le protezioni (limite giornaliero, max 3, aggregato, vicinanza, spread, dati, notizie) | test a mano |
| **Simulazione/Backtest** | fill, SL/TP/pareggio, ambiguità stop-target prudente, gap, costi (commissioni, swap, rollover), **assenza di lookahead sulle decisioni multi-timeframe**, statistiche, copertura dati | test + sanity check su random walk (nessun profitto sistematico: −355 su 6 serie, costi inclusi) |
| **Live = Backtest** | il servizio dal vivo sui dati del DB produce lo **stesso segnale** (impronta, livelli, lotti, punteggio) e lo stesso esito/P&L del backtest | test di integrazione |
| Notizie | parsing calendario con fusi orari, classificazione, finestre 15/15 ed estese, indiscrezioni che non bloccano, reazione osservata | test + **calendario reale** (77 eventi) |
| Telegram | formato richiesto, dedupe, retry/backoff, categorie, controllo di validità prima dell'invio, token mai nei log/errori | test con trasporto simulato |
| Apprendimento | proposte solo con campione sufficiente, backtest in/fuori campione, verdetto, **nessuna modifica senza approvazione esplicita** | test di flusso completo |
| Sicurezza | login argon2 + JWT, rate limit, log accessi, fail-closed, token manomessi/scaduti | test |
| Affidabilità | riavvio del feed senza duplicati, disconnessione ⇒ nessun segnale e ripresa al ripristino, dati in ritardo, macchina a stati della connessione, health check | test di integrazione |
| Modalità | LIVE rifiutata ovunque (API, impostazioni, avvio) | test |
| Backup | dump → ripristino su database nuovo (16 tabelle e dati identici), file corrotto rifiutato | **prova eseguita su Postgres locale** |

**Dati reali verificati:** COT CFTC (60 settimane: identità dell'open interest e coerenza delle variazioni) e calendario economico ForexFactory (parsing e fusi orari).

## 2. Funzionalità incomplete o con limiti dichiarati
- **Nessun dato di prezzo reale è stato ricevuto**: il parsing dei provider (Twelve Data, OANDA) è testato su risposte nel formato documentato, non su risposte reali.
- **Con Twelve Data non ci sono bid/ask né volume**: bolle da range/ATR, profilo da tempo-a-prezzo, spread assunto. Footprint, Bid/Ask Imbalance e Open Interest intraday sono **non disponibili** (servono dati dei futures COMEX).
- **Valore «effettivo» delle notizie** non fornito dalla fonte; nessuna fonte per eventi geopolitici (solo inserimento manuale con stato confermato/indiscrezione).
- Il calendario di mercato **non modella le festività**; il filtro news storico per i backtest esiste solo dalla data di attivazione del calendario.
- I pesi e le soglie della strategia sono **punti di partenza ragionati, non validati**: nessuna evidenza di redditività. Il backtest su dati reali non è ancora stato eseguito.
- Un `choch_confirmed` già emesso non viene ritirato se il BOS che lo ha generato risulta poi falso; un Order Block non viene ritirato se la rottura che lo ha creato fallisce.
- Backtest lunghi richiedono molto storico M1 reale (con il piano gratuito: molte richieste) e il calcolo su 1 anno può richiedere minuti.
- Tasso USD→valuta del conto da impostare a mano (nessun feed FX).
- La dashboard non è una PWA installabile con funzionamento offline (non c'è service worker).

## 3. Cosa richiede servizi esterni
Provider dati (Twelve Data o OANDA practice) · bot Telegram · VPS + dominio · (opzionale) dati COMEX a pagamento · (opzionale) storage per backup off-site. Costi: COSTS.md.

## 4. Passi per dichiarare il sistema operativo (collaudo)
1. `docker compose up -d --build` sul VPS: tutti i servizi *healthy* (mai provato qui: nessun daemon Docker disponibile).
2. `python -m davicash.data.check` con la chiave reale: candele M1 reali e stato OK.
3. Verificare per almeno 7 giorni di funzionamento continuo: nessuna perdita di dati, gap colmati, riconnessioni, notifiche ricevute senza duplicati, backup giornalieri.
4. Backfill storico e **backtest su dati reali** (≥ 6 mesi) con verifica del verdetto fuori campione prima di fidarsi dei punteggi.
5. Prova su iPhone reale (login, grafico, tooltip, pulsanti).
6. Solo dopo, valutare un periodo di paper trading prolungato. Il trading reale richiede una nuova specifica, un collegamento broker non presente e una decisione esplicita: **non è abilitato e non va abilitato** senza tutte le protezioni verificate.
