# Motore dati di mercato (Fase 2)

## Provenienza dei dati
| Provider | Cosa fornisce | Bid/Ask | Tick | Timestamp | Limiti |
|---|---|---|---|---|---|
| **Twelve Data** (`DATA_PROVIDER=twelvedata`) | Candele OHLC 1min…1day via REST `time_series` | **No** (solo OHLC; il "prezzo" è la chiusura dell'ultima candela M1) | **No** | al minuto | Piano gratuito ~8 richieste/min e ~800/giorno → polling candele ogni 120 s; WebSocket solo a pagamento |
| **OANDA practice** (`DATA_PROVIDER=oanda`) | Candele (mid) + prezzi bid/ask via REST `pricing` | **Sì** | polling REST ogni 2 s (lo streaming HTTP non è usato) | nanosecondi (troncati a µs) | Solo ambiente practice; l'host live è volutamente non configurabile; disponibilità API dipende dal paese |

Ogni candela salvata riporta la `source` (provider, oppure `agg:<provider>` per quelle aggregate) e ogni evento di feed il tipo di prezzo (`bid_ask` oppure `last_candle_close`). La dashboard mostra "n/d" per bid/ask quando il provider non li fornisce: non vengono mai stimati.

## Flusso
`provider.fetch_candles` → validazione (OHLC coerente, no futuro, no duplicati, no salti >3%) → upsert M1 (solo candele **chiuse**) → aggregazione M5/M15/H1/H4/D1 (solo bucket chiusi; `n_source`/`n_expected`/`complete` indicano la completezza) → heartbeat `feed` + NOTIFY → WebSocket → dashboard.

Convenzioni: H4 e D1 ancorati alle 17:00 New York; M5/M15/H1 allineati all'ora UTC. Mercato aperto: dom 17:00 ET → ven 17:00 ET con pausa 17-18 ET. **Le festività non sono modellate** (in tali giorni lo stato sarà "dati in ritardo").

## Stati del feed
- **Connessione:** `connected` · `disconnected` (≥3 errori consecutivi) · `unknown` (nessun tentativo concluso)
- **Mercato:** aperto / chiuso
- **Dati:** `fresh` · `delayed` (età > `FRESH_MAX_AGE_S` a mercato aperto, o connessione interrotta) · `market_closed` · `no_data`
- Il motore potrà emettere segnali solo con `connected` + `fresh` (`FeedStatus.tradable_data`).

## Riconnessione
Backoff esponenziale 1 s → 60 s (+jitter) sugli errori di rete; 429 → attesa ≥60 s; 401/403 → ritento ogni 300 s senza martellare. All'avvio: backfill dall'ultima candela salvata (max `BACKFILL_DAYS`). Ogni 10 min: ricerca gap M1 (ultime 48 h, solo a mercato aperto), tentativo di riempimento, dopo 2 tentativi falliti il gap diventa `unfillable` (tabella `data_gaps`).

## Comandi
- Test connessione (nessuna scrittura): `python -m davicash.data.check`
- Storico: `python -m davicash.data.backfill --days 30`
- Il feed gira nel processo `engine` (`docker compose up`).

## Dashboard temporanea
`web/index.html` (statica, servita da Caddy) mostra prezzo, bid/ask/mid, stati e mini-grafico M1 con aggiornamento WebSocket. Sarà sostituita dalla PWA React nella Fase 9. Su server pubblico impostare `DASHBOARD_TOKEN` (aprire la pagina con `?token=...` una volta); l'autenticazione completa arriva nella Fase 8.
