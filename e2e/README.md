# Test end-to-end (Playwright, telefono 390×844)

Richiedono: Postgres con le migrazioni applicate, API in esecuzione su `localhost:8000`
(`uvicorn davicash.api.main:app`), e Playwright (`NODE_PATH=$(npm root -g) node e2e/<file>`).
Gli script scrivono nella tabella `system_heartbeat` e la ripuliscono a fine test: usare un database di sviluppo.

- `spread.e2e.js` — riquadro SPREAD: normale, critico, feed non disponibile (nessun valore vecchio come attuale).
- `time_decay.e2e.js` — segnali in attesa/scaduti/invalidati/liquidità consumata, pannello LIVE, impostazioni.
- `sessions.e2e.js` — sessioni di mercato sul grafico LIVE (richiede candele nel DB: le inserisce e le rimuove).
- `fib.e2e.js` — Fibonacci interattivo (mouse e tocco).
- `radar.e2e.js` — pagina RADAR e livelli HTF sul grafico; si autoalimenta con `seed_radar.py` (API avviata con `MACRO_PROVIDER=twelvedata`).
- `demo.e2e.js` — demo pubblica statica (nessun server).

Test unitari del frontend (matematica Fibonacci): `cd web && node --test`.
