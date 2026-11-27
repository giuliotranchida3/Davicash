# DAVICASH – Istruzioni permanenti per Claude

Progetto: agente di analisi XAU/USD (Python/FastAPI/PostgreSQL/React). Specifiche complete in `DAVICASH_SPEC.md`: leggerle all'inizio di ogni sessione.

## Regole inderogabili
1. **Solo simulazione.** Mai scrivere codice che esegue ordini reali o si collega a conti di trading. `EXECUTION_MODE` ammette solo `paper`.
2. **Mai dati di mercato inventati o simulati** in runtime. Se il feed non è disponibile, il sistema lo dichiara e non emette segnali. Dati sintetici ammessi solo come fixture di test, dichiarate come tali.
3. **Mai inventare segnali.** Ogni segnale deve elencare le condizioni verificabili che lo hanno generato.
4. **Non dichiarare completato nulla che non sia stato testato.** Riportare comando eseguito ed esito reale; se un test fallisce o è saltato, dirlo.
5. **Modularità:** moduli di analisi puri (candele → dati), nessuna dipendenza da DB/rete; stessa logica in live e backtest.
6. **Non cancellare funzionalità esistenti.** Cambi di comportamento solo con migrazione/versione di strategia (`strategy_versions`).
7. **Documentazione:** a fine di ogni fase aggiornare `DAVICASH_SPEC.md` (registro avanzamento, sezioni modificate) e `docs/`.
8. **Fasi:** seguire il piano (sez. 13); non iniziare una fase senza approvazione dell'utente.
9. **Segreti:** mai nel repo; solo `.env` (con `.env.example` aggiornato).
10. **Privacy:** non inviare a servizi esterni dati personali dell'utente.
11. Non fare commit/push/PR senza richiesta dell'utente. Branch di sviluppo: `claude/magical-noether-o9pk2l`.

## Convenzioni
- Python 3.12, tipizzato (mypy), formattazione/lint con ruff. Timestamp sempre UTC `timestamptz`.
- Prezzi con `Decimal`/`numeric` nel DB; mai float per denaro/saldo.
- Test: pytest (backend), Vitest/Playwright (frontend). Prima di chiudere una fase: eseguire l'intera suite.
- Lingua: documentazione e UI in italiano; codice e commenti tecnici in inglese.
- Il resto del repository (`/src`, Bunker 365) è un progetto separato: non modificarlo.

## Aggiunte (fasi segnali/rischio/notizie/Telegram/backtest/produzione)
12. **Nessun ordine reale**: la modalità LIVE non esiste (rifiutata in API, impostazioni e avvio). Non aggiungere codice di collegamento ai broker senza nuova specifica e approvazione esplicita dell'utente.
13. **Decisioni operative deterministiche** (`trading/signals.py`, `trading/risk.py`): l'IA/LLM può spiegare, mai decidere. Ogni segnale deve elencare le conferme che lo provano; nessun doppio conteggio dello stesso evento.
14. **Stessa logica in live e backtest**: usare `decide()` e `simulate()`; ogni modifica va coperta da test di no-lookahead (`test_backtest.py`) e dal test live==backtest (`test_trading_service.py`).
15. **Le regole non cambiano da sole**: l'apprendimento (`trading/learning*.py`) propone; serve backtest fuori campione + approvazione esplicita (`/learning/proposals/{id}/approve`).
16. **Segreti solo in `.env`** (token Telegram, JWT, hash password, chiavi provider): mai nel codice, nei log, nelle risposte d'errore.
17. **Niente dati inventati** nemmeno nell'interfaccia: valori mancanti si mostrano come «n/d»; disconnessione e blocchi sono sempre visibili.
18. Prima di dichiarare «operativo» seguire `docs/RELEASE_REPORT.md` (sezione 4); non dichiarare verificato ciò che non è stato eseguito (feed reale, Docker, Telegram, VPS, iPhone).
19. **Radar**: può solo penalizzare o bloccare, mai aggiungere punti per informazioni già contate dal punteggio; ogni controllo è spiegato e registrato (`decision.radar`, snapshot). Dato mancante = «n/d»/«in attesa di collegamento», senza effetto. Una modifica al Radar va coperta dal test live==backtest.
20. **Walk-Forward Gate**: la strategia è «VALIDATA» solo se TUTTI i criteri sono soddisfatti; mai dichiararla validata per un buon backtest.
21. Ogni schermata nuova va provata su telefono (390 px) senza overflow orizzontale: `e2e/*.e2e.js`.
