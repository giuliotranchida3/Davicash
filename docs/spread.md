# Spread XAU/USD (acquisito automaticamente)

Codice puro: `backend/src/davicash/analysis/spread.py`. Integrazione: `data/feed.py` (`_spread_snapshot`), filtro del rischio in `trading/risk.py`, dashboard `web/widgets.js`.

## Regole
- **Nessun valore manuale, fisso o simulato.** Spread = `ask − bid` di una quotazione reale del provider. L'utente non può modificarlo.
- Convenzione: **1 punto = 0,01 USD, 1 pip = 0,10 USD** (XAU/USD a 2 decimali). I broker possono differire: i USD sono sempre mostrati accanto.
- Quotazioni incoerenti (bid/ask ≤ 0 o ask < bid) sono scartate e contate (`rejected_quotes`).
- **Baseline** = mediana dei campioni degli ultimi 30 minuti (servono ≥ 20 campioni, altrimenti stato «BASELINE IN COSTRUZIONE», che non blocca nulla).
- **Stato:** normale (< 2× mediana), elevato (≥ 2×), critico (≥ 3×). I moltiplicatori sono `spread_warn_mult` / `spread_block_mult` nelle impostazioni di rischio.
- **Allargamento improvviso:** stato almeno «elevato» e spread ≥ 1,5× quello della quotazione precedente.
- **Massimo e medio:** per giornata di trading (rollover 17:00 New York, ora legale USA gestita). Per sessione di mercato arriverà con l'indicatore sessioni.
- **Feed non disponibile** (disconnesso, dati vecchi, mercato chiuso, provider senza bid/ask): stato `unavailable`, la dashboard mostra «FEED NON DISPONIBILE», il motivo, l'**ultimo aggiornamento ricevuto** e, etichettato «NON attuale», l'ultimo valore noto. Il vecchio valore non è mai presentato come attuale.

## Effetto sul motore decisionale
- Spread **critico** (≥ `spread_block_mult` × mediana): il segnale è **bloccato**, con il motivo nel giudizio (`spread anomalo …`).
- Spread **elevato**: avviso nel segnale.
- Spread non disponibile perché il provider non fornisce bid/ask (es. Twelve Data): il rischio usa lo spread **assunto** (`assumed_spread`) e il segnale lo dichiara (`spread_source: assumed`); con quotazioni reali è `observed`.
- Feed non affidabile: nessun nuovo segnale (già garantito da `data_ok`).

## Persistenza e API
- Tabella `spread_stats` (aggregato al minuto: n, media, min, max, ultimo bid/ask, fonte). La baseline si ripristina dopo un riavvio.
- `GET /market/spread?minutes=120` → `snapshot` (stato attuale), `history` (minuti), `source`.
- Lo stato compare anche in `GET /summary` → `feed.spread` e nell'evento WebSocket `feed`.

## Limiti noti
- **Con Twelve Data lo spread reale non esiste.** Serve un provider bid/ask (OANDA, o il broker quando verrà collegato).
- Il test con quotazioni reali non è stato eseguito (token OANDA non funzionante in questo ambiente); la logica è provata con quotazioni **sintetiche di test**.
