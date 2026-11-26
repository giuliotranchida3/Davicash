# Demo pubblica di DAVICASH

`davicash/demo/` è un sito statico (nessun server): la **stessa dashboard** dell'app, con `demo-mock.js` che sostituisce le chiamate `/api` con
risposte registrate da `demo-data.json`. Prezzi, candele, segnali, statistiche e backtest sono **sintetici** (nastro «DEMO» sempre visibile);
COT (CFTC) e calendario economico sono dati reali al momento della registrazione.

Ricostruire i dati: avviare l'API su un database con dati sintetici e lanciare, dal backend con il suo venv:
`PYTHONPATH=tests python ../demo-tools/seed_demo.py` → `uvicorn davicash.api.main:app --port 8000` → `python ../demo-tools/capture_demo.py`
(scrive `/tmp/demo-data.json`, da copiare in `davicash/demo/`). Poi copiare `davicash/web/*.js|css` in `davicash/demo/` se la dashboard cambia.
Pubblicazione: il workflow `.github/workflows/pages.yml` la copia in `dist/davicash-demo/` (https://<utente>.github.io/<repo>/davicash-demo/).
