# Test end-to-end (Playwright, telefono 390×844)

Richiedono: Postgres con le migrazioni applicate, API in esecuzione su `localhost:8000`
(`uvicorn davicash.api.main:app`), e Playwright (`NODE_PATH=$(npm root -g) node e2e/<file>`).
Gli script scrivono nella tabella `system_heartbeat` e la ripuliscono a fine test: usare un database di sviluppo.

- `spread.e2e.js` — riquadro SPREAD: normale, critico, feed non disponibile (nessun valore vecchio come attuale).
