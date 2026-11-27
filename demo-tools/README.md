# Demo pubblica di DAVICASH

`davicash/demo/` è un sito statico (nessun server): la **stessa dashboard** dell'app, con `demo-mock.js` che sostituisce le chiamate `/api` con
risposte registrate da `demo-data.json`. Prezzi, candele, segnali, statistiche e backtest sono **sintetici** (nastro «DEMO» sempre visibile);
COT (CFTC) e calendario economico sono dati reali al momento della registrazione.

Ricostruire i dati (l'API va avviata con `MACRO_PROVIDER=twelvedata` per mostrare il DXY simulato): avviare l'API su un database con dati sintetici e lanciare, dal backend con il suo venv:
`PYTHONPATH=tests python ../demo-tools/seed_demo.py` → `uvicorn davicash.api.main:app --port 8000` → `python ../demo-tools/capture_demo.py`
(scrive `/tmp/demo-data.json`, da copiare in `davicash/demo/`). Poi copiare `web/*.js|css` in `demo/` se la dashboard cambia (`app, chart, fib, flow, pages1-3, radar, widgets, style`) e verificare con `node e2e/demo.e2e.js`. Gli script del `<head>` di `demo/index.html` devono restare allineati a `web/index.html` (più `demo-mock.js`).
Pubblicazione: il workflow `.github/workflows/pages.yml` la copia in `dist/davicash-demo/` (https://<utente>.github.io/<repo>/davicash-demo/).
