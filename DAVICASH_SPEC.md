# DAVICASH – Specifiche tecniche

> Stato: **SISTEMA COMPLETO IN CODICE, NON DICHIARATO OPERATIVO (vedi docs/RELEASE_REPORT.md); collegamento al feed REALE non ancora verificato (vedi registro Fase 2).** Provider: Twelve Data (OANDA practice disponibile come alternativa, token non accettato in sandbox).
> Ultimo aggiornamento: 2026-11-26

## 1. Obiettivo

Agente IA autonomo che monitora XAU/USD 24/5 (il mercato dell'oro spot chiude nel weekend), analizza più timeframe, individua opportunità BUY/SELL con logica Smart Money Concepts (SMC) + analisi tecnica, calcola ingresso/SL/TP, notifica via Telegram e registra tutto.

**Vincoli non negoziabili**
1. Solo **simulazione (paper trading)**. Nessun collegamento a conti reali, nessuna API di esecuzione ordini. Un flag `EXECUTION_MODE=paper` è l'unico valore ammesso in v1 e il codice di esecuzione reale non viene scritto.
2. Solo dati di mercato **reali** da un provider. Se il feed cade, il sistema mostra "DATI NON DISPONIBILI" e **non emette segnali**. Nessun dato inventato o generato.
3. Ogni segnale deve elencare le **condizioni verificabili** che lo hanno generato (spiegabilità). Nessun segnale "a sentimento".
4. Nessuna funzionalità è "completata" senza test eseguiti e risultati riportati.
5. Onestà sulle performance: la redditività **non è garantita**. La strategia va validata con backtest e poi con forward test in paper trading prima di fidarsene.

## 2. Decisioni tecnologiche (con alternative)

| Area | Scelta | Perché | Alternativa scartata |
|---|---|---|---|
| Motore analisi | Python 3.12, pandas + numpy | Standard per analisi quantitativa; indicatori scritti in casa (ATR/EMA/RSI sono banali) per evitare TA-Lib (compilazione C) | TA-Lib, pandas-ta |
| Backend | FastAPI + SQLAlchemy 2 (async) + Alembic | Richiesto; async nativo, WebSocket integrati | Django (più pesante) |
| Database | PostgreSQL 16 (+ estensione **TimescaleDB** opzionale) | Richiesto; Timescale rende efficienti candele/tick e retention. Si parte con Postgres puro e partizioni semplici; Timescale è attivabile senza cambiare il codice | SQLite (no concorrenza), InfluxDB (un DB in più) |
| Messaggistica interna | **Postgres LISTEN/NOTIFY** | Evita Redis = un servizio in meno da gestire per un utente singolo | Redis pub/sub (da introdurre solo se serve scalare) |
| Frontend | **React + Vite + TypeScript, PWA** | Dashboard autenticata, non serve SSR/SEO → Next.js aggiunge complessità senza benefici. PWA = installabile su smartphone, usabile come app | Next.js |
| UI | Tailwind + shadcn/ui, grafici **TradingView Lightweight Charts** (open source) | Candele, zone OB/FVG, linee entry/SL/TP disegnabili; ottimo su mobile | Highcharts (licenza) |
| Real time | WebSocket FastAPI → dashboard | Richiesto | SSE |
| Notifiche | Telegram Bot API via `httpx` | Semplice, gratuito, nessuna libreria pesante | python-telegram-bot |
| Deploy | Docker Compose: `db`, `engine`, `api`, `web`, `caddy` | Un comando; Caddy dà HTTPS automatico (necessario per PWA/smartphone) | Kubernetes (eccessivo) |
| Auth | Utente singolo, password con argon2 + JWT a scadenza breve, rate limit login | Dashboard esposta a Internet: non può essere aperta | Nessuna auth (inaccettabile) |
| Test | pytest, pytest-asyncio, Hypothesis, Vitest, Playwright | | |
| Qualità | ruff, mypy, pre-commit, GitHub Actions | | |

Il motore (`engine`) e l'API sono **processi separati**: se la dashboard si riavvia, l'analisi non si ferma.

## 3. Architettura

```
 Provider dati (REST/WS)
        │
        ▼
 ┌──────────────┐   candele chiuse    ┌────────────────────────┐
 │ ingestion    │ ───────────────────▶│ PostgreSQL             │
 │ (feed+gap    │                     │ candles, zones, signals│
 │  backfill)   │                     │ paper_trades, ...      │
 └──────┬───────┘                     └───────────▲────────────┘
        │ evento "nuova candela"                  │
        ▼                                         │
 ┌──────────────────────────────┐                 │
 │ analysis engine              │                 │
 │ structure → zones → bias →   │─────────────────┘
 │ setup → risk → signal        │
 └──────┬───────────────────────┘
        │ segnale / aggiornamento trade
        ├──▶ paper broker (fill, SL/TP, PnL)
        ├──▶ notifier (Telegram)
        └──▶ NOTIFY ──▶ FastAPI ──WebSocket──▶ Dashboard (smartphone/desktop)
```

Flusso: il feed produce tick/candele → solo a **candela chiusa** si esegue l'analisi dei timeframe (niente repaint, risultati riproducibili e backtestabili con lo stesso codice) → il paper broker valuta SL/TP a ogni tick/candela → tutto viene scritto su DB → evento verso notifier e dashboard.

**Principio chiave:** la stessa funzione di analisi gira in live e in backtest (`engine.analyze(candles_until_t)`), così il backtest è fedele al live.

### Timeframe
- Contesto/bias: **D1, H4**
- Struttura/zone: **H1, M15**
- Entry/conferma: **M5** (M1 opzionale in seguito)
Le candele superiori sono **aggregate** dalle M1/M5 ricevute (o scaricate dal provider) e verificate per coerenza.

## 4. Motore di analisi (SMC)

Moduli, ciascuno puro (input candele → output dati) e testabile in isolamento:

1. **swings**: swing high/low con fractal a N barre (N configurabile), solo conferme su barre chiuse.
2. **structure**: trend, BOS (break of structure), CHoCH (change of character) per timeframe.
3. **liquidity**: equal highs/lows, massimi/minimi di sessione (Asia/Londra/NY), massimi/minimi previous day/week, sweep rilevati.
4. **zones**: Order Block (ultima candela opposta prima dell'impulso che rompe struttura), Fair Value Gap (gap a 3 candele), stato (fresca / mitigata / invalidata), premium/discount.
5. **bias**: bias direzionale multi-timeframe (D1/H4 concordi → bias forte).
6. **sessions**: killzone Londra/NY (fuso orario esplicito, gestione ora legale).
7. **filters**: spread massimo, ATR minimo/massimo, filtro news ad alto impatto (finestra pre/post evento), mercato chiuso/rollover.
8. **setup**: regola base BUY: bias rialzista HTF + sweep di liquidità sotto in discount + CHoCH rialzista su M15/M5 + retest di OB/FVG; SELL speculare.
9. **risk**: entry sul retest della zona, **SL** oltre la struttura invalidante + buffer ATR, **TP1/TP2** sulla liquidità opposta successiva, **R:R minimo** configurabile (default 1:2), dimensione posizione simulata in funzione del rischio % (default 1%).
10. **scoring**: punteggio di confluenza **a regole esplicite** (ogni condizione pesa un valore dichiarato). Nessun modello opaco in v1. Segnale emesso solo sopra soglia configurabile.

Ogni segnale salva: timeframe coinvolti, elenco condizioni soddisfatte, zona, livelli, punteggio, versione della strategia e snapshot dei parametri.

**IA:** in v1 "IA" = agente autonomo basato su regole. Il machine learning (es. filtro di qualità del segnale addestrato sullo storico) è una fase successiva e solo dopo aver accumulato dati e un baseline misurato. Un LLM (API Claude) può essere aggiunto **opzionalmente** per generare il commento testuale del segnale o il report giornaliero, mai per decidere gli ingressi.

## 5. Paper trading

- Conto virtuale (saldo iniziale configurabile), rischio per trade, max trade aperti, max perdita giornaliera (kill switch).
- Fill **realistici**: ordine limite eseguito solo se il prezzo reale lo tocca; spread e slippage configurabili; SL/TP valutati con il prezzo bid/ask quando disponibile, altrimenti con regola prudente (se SL e TP nella stessa candela → si assume SL).
- Stati trade: `PENDING → OPEN → TP1_HIT → CLOSED_TP | CLOSED_SL | CLOSED_MANUAL | EXPIRED | CANCELLED`.
- Gestione: spostamento a break-even dopo TP1, chiusura parziale (configurabile).
- Tutti gli eventi in `trade_events` (audit completo).

## 6. Database (PostgreSQL)

| Tabella | Contenuto principale |
|---|---|
| `candles` | `symbol, timeframe, ts_open (timestamptz UTC), open, high, low, close, volume, source` — PK (`symbol, timeframe, ts_open`), upsert idempotente |
| `ticks` | opzionale, retention breve (es. 7 gg) |
| `data_gaps` | buchi rilevati e stato del backfill |
| `swings`, `structure_events` | swing, BOS/CHoCH per timeframe |
| `zones` | tipo (OB/FVG/liquidity), timeframe, range prezzo, stato, creata/mitigata/invalidata |
| `signals` | direzione, entry, SL, TP1, TP2, R:R, score, motivazioni (JSONB), `strategy_version_id`, stato |
| `paper_trades` | collegato a `signals`; fill, PnL, R multiplo, durata |
| `trade_events` | log append-only del ciclo di vita |
| `account_snapshots` | equity curve nel tempo |
| `notifications` | messaggio, canale, esito, tentativi |
| `strategy_versions` | parametri (JSONB) con versioning; ogni segnale punta alla versione usata |
| `backtest_runs`, `backtest_trades` | risultati e metriche |
| `settings` | configurazione modificabile da dashboard |
| `users`, `audit_log` | accesso e azioni |
| `system_heartbeat` | stato feed/engine, latenza, ultimo dato |

Indici su (`symbol, timeframe, ts_open`), `signals(created_at)`, `paper_trades(status)`. Migrazioni con Alembic. Backup giornaliero `pg_dump` (cron nel compose) con retention 14 giorni. Il volume del DB è persistente: lo storico sopravvive a riavvii e aggiornamenti.

## 7. API

**REST (`/api/v1`)** – tutte autenticate tranne `/health`
- `POST /auth/login`, `POST /auth/refresh`
- `GET /health`, `GET /system/status` (feed, ultimo tick, latenza, engine vivo, DB)
- `GET /market/candles?timeframe=&from=&to=`
- `GET /market/structure?timeframe=` · `GET /market/zones?status=`
- `GET /signals` (filtri: stato, direzione, data) · `GET /signals/{id}`
- `GET /trades` · `GET /trades/{id}` · `POST /trades/{id}/close` (chiusura manuale simulata)
- `GET /account` · `GET /account/equity`
- `GET /stats` (win rate, expectancy, profit factor, max drawdown, per sessione/direzione)
- `GET/PUT /settings` · `GET/POST /strategies` (versioni parametri)
- `POST /backtests` · `GET /backtests/{id}`
- `POST /notifications/test` (invio di prova Telegram)
- `GET /export/trades.csv`

**WebSocket (`/ws`)** – canali: `price`, `candle`, `signal`, `trade`, `system`. Autenticato con token; riconnessione automatica lato client.

## 8. Dashboard (mobile-first, PWA)

Schermate: **Live** (grafico + zone + segnale attivo + stato feed), **Segnali** (lista con motivazioni), **Trade** (aperti/storico), **Statistiche** (equity curve, metriche), **Backtest**, **Impostazioni** (rischio, sessioni, soglie, Telegram, strategia), **Sistema** (salute feed/engine/DB, log). Tema scuro/chiaro, barra di navigazione in basso su mobile, badge permanente "SIMULAZIONE", indicatore feed (verde/giallo/rosso) con ultimo tick.

## 9. Struttura cartelle

```
davicash/
├── DAVICASH_SPEC.md        # questo file
├── CLAUDE.md               # istruzioni permanenti
├── docker-compose.yml  docker-compose.dev.yml  .env.example  Makefile
├── deploy/                 # Caddyfile, script backup/restore
├── backend/
│   ├── pyproject.toml  alembic.ini
│   ├── migrations/
│   ├── src/davicash/
│   │   ├── core/           # config, logging, db, tempo/UTC
│   │   ├── data/           # providers/ (base, twelvedata, oanda, ...), aggregator, gaps, backfill
│   │   ├── analysis/       # swings, structure, liquidity, zones, bias, sessions, filters, setup, risk, scoring
│   │   ├── strategy/       # configurazione e versioning strategie
│   │   ├── paper/          # broker simulato, conto, gestione trade
│   │   ├── backtest/       # replay storico, metriche, walk-forward
│   │   ├── notify/         # telegram, formattazione messaggi, retry/dedup
│   │   ├── engine/         # orchestratore, scheduler, heartbeat
│   │   ├── api/            # routers, schemas, ws, auth
│   │   └── models/         # modelli SQLAlchemy
│   └── tests/              # unit, integration, replay con dati reali storici
├── frontend/               # React + Vite + TS
│   └── src/ (pages, components, charts, hooks, api, ws, pwa)
└── docs/                   # runbook, decisioni (ADR), changelog
```

## 10. Dipendenze

**Backend:** fastapi, uvicorn, sqlalchemy[asyncio], asyncpg, alembic, pydantic-settings, pandas, numpy, httpx, websockets, argon2-cffi, pyjwt, structlog, tenacity. **Dev:** pytest, pytest-asyncio, hypothesis, ruff, mypy, testcontainers.
**Frontend:** react, vite, typescript, tailwindcss, lightweight-charts, @tanstack/react-query, zustand, vite-plugin-pwa. **Dev:** vitest, playwright.
**Infra:** Docker, Docker Compose, Caddy, PostgreSQL 16 (+ TimescaleDB opzionale).

## 11. Fornitore dati XAU/USD (decisione da prendere)

Punto più critico: XAU/USD è spot OTC, non esiste un prezzo unico; ogni broker ha il suo feed con differenze di pochi centesimi/decine di centesimi. Per coerenza futura conviene usare un feed vicino al broker che si userà (se mai).

| Opzione | Pro | Contro |
|---|---|---|
| **OANDA v20 (conto practice gratuito)** | Streaming reale gratuito, bid/ask, storico M1+ | Disponibilità API dipende dal paese/entità OANDA: **da verificare per te** |
| **Twelve Data** | Facile, REST con storico, copre XAU/USD | Piano gratuito limitato (~8 richieste/min), il WebSocket è di norma nei piani a pagamento |
| Altri (Polygon/Massive, Finnhub, cTrader Open API, Dukascopy per storico) | Alternative | Verificare copertura XAU/USD e licenza |
| MetaTrader 5 | Feed del broker | Solo Windows, difficile da containerizzare: sconsigliato |

**Proposta:** interfaccia `DataProvider` astratta (cambiare fornitore = un file). MVP con **OANDA practice se disponibile, altrimenti Twelve Data** (polling M1 con REST, sufficiente per analisi a candela chiusa). Storico per backtest da fonte separata (Dukascopy o provider scelto), dichiarando sempre la fonte.

## 12. Costi stimati (ordini di grandezza, **da verificare ai listini attuali**)

| Voce | Costo |
|---|---|
| VPS Docker (es. Hetzner/Contabo/OVH, 2 vCPU, 4 GB RAM) | ~€5–10/mese |
| Dominio (o sottodominio gratuito tipo DuckDNS) | ~€10–15/anno (o €0) |
| HTTPS (Caddy + Let's Encrypt) | €0 |
| Telegram Bot API | €0 |
| Dati: OANDA practice | €0 |
| Dati: Twelve Data gratuito (polling) | €0 |
| Dati: Twelve Data con WebSocket | ~€80–100/mese |
| Calendario economico (news) | €0 con limiti (es. Finnhub/fonti gratuite) o piano a pagamento |
| Backup off-site (opzionale, es. object storage) | ~€1–3/mese |
| LLM opzionale per commenti | pochi €/mese |
| **Totale MVP realistico** | **~€6–15/mese** (≈€90–115 con feed WebSocket a pagamento) |

## 13. Piano di sviluppo (ogni fase termina con test, documentazione aggiornata e tua approvazione)

| Fase | Contenuto | Criterio di accettazione |
|---|---|---|
| **0** | Questo piano | Approvazione dell'utente |
| **1** | Scheletro: repo, Docker Compose, Postgres, migrazioni, config, logging, CI, `/health` | `docker compose up` avvia tutto; test CI verdi |
| **2** | Dati: provider astratto + implementazione scelta, ingestion, aggregazione TF, rilevamento gap e backfill, persistenza | Dati reali scritti nel DB; riavvio senza perdita né duplicati; gap colmati |
| **3** | Analisi: swings, struttura, liquidità, OB/FVG, sessioni, bias | Test unitari su casi costruiti a mano + verifica visiva su grafico reale |
| **4** | Setup, risk, scoring, segnali con motivazioni, versioning strategia | Segnali riproducibili: stessi input → stessi output |
| **5** | Paper broker + trade lifecycle + statistiche | Test di fill/SL/TP/casi limite (SL e TP nella stessa candela, gap di prezzo) |
| **6** | Backtest/replay con lo stesso motore + metriche + walk-forward | Report su storico reale; strategia **non** promossa se non supera soglie dichiarate |
| **7** | Telegram: segnali, aggiornamenti trade, alert di sistema, dedup/retry | Messaggio reale ricevuto; nessun duplicato al riavvio |
| **8** | API REST + WebSocket + auth | Test API; WS riceve eventi in tempo reale |
| **9** | Dashboard PWA mobile-first | Test e2e + prova su smartphone reale |
| **10** | Hardening e deploy 24/7: backup, monitoraggio, alert se feed/engine fermi, runbook, prova di restore | Soak test ≥ 7 giorni continui in paper |
| **11 (poi)** | Ottimizzazione e eventuale ML | Solo dopo dati sufficienti e baseline misurato |

## 14. Piano di test

- **Unit:** ogni modulo di analisi con candele sintetiche **dichiarate come fixture di test** (mai presentate come dati di mercato) per verificare la logica; indicatori confrontati con valori di riferimento calcolati indipendentemente.
- **Property-based (Hypothesis):** invarianti (SL sempre dal lato giusto, R:R ≥ minimo, nessun segnale con dati mancanti, aggregazione TF coerente con le M1).
- **Replay su storico reale:** il motore rigioca giornate vere; verifica visiva di swing/OB/FVG su grafico; determinismo.
- **Integrazione:** Postgres reale (testcontainers), provider simulato **solo nei test** per ingestion, riavvio, gap, duplicati.
- **Resilienza:** caduta feed, DB giù, riavvio container, clock skew, Telegram non raggiungibile (retry + coda), fine settimana/festivi, cambio ora legale.
- **Backtest:** metriche (win rate, expectancy, profit factor, max drawdown, R medio), costi inclusi, out-of-sample e walk-forward per evitare overfitting.
- **API/E2E:** pytest + httpx; Playwright su viewport mobile.
- **Sicurezza:** auth, rate limit, nessun segreto nel repo (`.env`), dipendenze auditate.
- **Soak test:** ≥ 7 giorni 24/5 in paper prima di considerare il sistema stabile.

## 15. Sicurezza e affidabilità

Segreti solo in `.env`/variabili d'ambiente; HTTPS obbligatorio; login con rate limit; container non-root; backup + prova di restore; heartbeat con alert Telegram se feed o engine tacciono > soglia; timestamp sempre UTC, conversione solo in UI; idempotenza ovunque (upsert candele, dedup notifiche).

## 16. Rischi e limiti dichiarati

- Nessuna strategia SMC garantisce profitto; il valore del sistema è **misurabile** solo con backtest + forward test.
- Il feed del provider può differire dal broker reale: i risultati simulati sono indicativi.
- Il rilevamento SMC ha parti soggettive (definizione di OB, validità di un CHoCH): ogni scelta sarà esplicita, parametrizzata e documentata.
- L'oro è molto sensibile alle news (CPI, NFP, FOMC): il filtro news è parte del MVP.
- Il passaggio al trading reale **non è previsto** in questo progetto senza una nuova specifica e una tua decisione esplicita.

## 17. Decisioni aperte (richieste all'utente)

1. Provider dati: OANDA practice (se disponibile nel tuo paese) o Twelve Data? Budget per feed a pagamento?
2. Hosting: hai già un VPS/dominio o li configuriamo da zero?
3. Stile operativo: intraday (M15/M5, più segnali) o swing (H1/H4, pochi segnali)?
4. Rischio simulato di default (proposto 1% per trade, max 3% perdita giornaliera) e saldo virtuale iniziale (proposto 10.000 USD)?
5. Telegram: un solo destinatario (tu) o un gruppo?
6. Posizione nel repository: `davicash/` dentro `Ggg` (proposto) oppure repository dedicato?

## 18. Registro avanzamento

| Data | Fase | Stato |
|---|---|---|
| 2026-11-26 | 0 – Piano tecnico | Redatto, in attesa di approvazione |
| 2026-11-26 | 0 – Piano tecnico | Approvato; provider dati: OANDA practice. Le altre decisioni aperte usano i default proposti (rischio 1%, max 3% giornaliero, saldo 10.000 USD, un solo destinatario Telegram, `davicash/` dentro `Ggg`) |
| 2026-11-26 | 1 – Scheletro | Codice scritto. **Verificato:** migrazione Alembic su Postgres 16 reale, 5 test pytest OK (config, `/health` con/senza heartbeat engine, chiave primaria e CHECK OHLC su `candles`), ruff e mypy strict OK, `docker compose config` valido, engine avviato a mano con heartbeat scritto. **NON verificato:** build delle immagini e `docker compose up` (nel sandbox non c'è il daemon Docker); la CI GitHub Actions non è ancora stata eseguita. Da provare sul VPS/PC dell'utente. Il frontend e il servizio `web` sono rimandati alla Fase 9; Caddy per ora serve solo l'API. |

### Note Fase 1
- Tabelle create: `candles`, `system_heartbeat`, `settings` (le altre arrivano con le rispettive fasi, via migrazioni).
- `EXECUTION_MODE` accetta solo `paper`; `OANDA_ENVIRONMENT=live` è rifiutato dalla validazione della configurazione (testato).
- Prerequisito per la Fase 2: `OANDA_API_TOKEN` e `OANDA_ACCOUNT_ID` di un conto practice (da inserire in `.env`, mai nel repo).
| 2026-11-26 | 2 – Motore dati | Provider astratto (Twelve Data + OANDA practice), validazione, upsert idempotente, aggregazione M5-D1, gap detection/backfill, stati feed, riconnessione con backoff, eventi NOTIFY→WebSocket, dashboard temporanea (`web/`). Dettagli in `docs/market-data.md`. **Verificato:** 35 test pytest (parsing con risposte SINTETICHE nel formato API, aggregazione/DST, mercato aperto/chiuso, matrice stati, riconnessione e recupero, gap fill/unfillable, idempotenza su Postgres reale, token dashboard), ruff e mypy strict OK, rendering della pagina e aggiornamento live via WebSocket in Chromium con dati di test. **NON verificato:** connessione a dati REALI. In questo ambiente sia OANDA sia Twelve Data rispondono 401: il proxy non inietta le credenziali (o i token non sono validi). Nessun prezzo reale è stato quindi ricevuto qui; il formato delle risposte è implementato dalla documentazione dei provider. Da eseguire dove la chiave funziona: `python -m davicash.data.check`. Bid/ask reali richiedono OANDA (Twelve Data non li fornisce). |
| 2026-11-26 | 3 – Analisi tecnica | EMA 21 (break/close/falso breakout/retest/distanza, solo chiusure), 7 pattern a candele, struttura (HH/HL/LH/LL, trend, consolidamento, BOS, inversione), 6 timeframe, persistenza (`analysis_events`, `analysis_snapshots`), API e pannello dashboard. Dettagli in `docs/technical-analysis.md`. **Verificato:** 75 test pytest in tutto (40 nuovi: EMA/ATR a mano e vs pandas, soglie di ogni pattern, eventi EMA, struttura, assenza di lookahead su prefissi, determinismo, persistenza idempotente su Postgres), ruff/mypy strict OK, rendering del pannello in Chromium con dati sintetici. Un bug reale trovato dai test (guardia EMA sulle barre `pre_bars` a inizio serie) è stato corretto. **NON verificato:** comportamento su dati di mercato reali (il feed non è ancora collegato, vedi Fase 2): soglie e parametri (`ta-1`) sono ragionevoli ma NON ottimizzati né validati; la loro utilità predittiva va misurata con il backtest (Fase 6). D1 e H4 richiedono storico sufficiente (BACKFILL_DAYS=90). |
| 2026-11-26 | 3b – Motore SMC | BOS (confermato/non confermato/falso), CHoCH (prima indicazione, conferma, falso), FVG con stati open/partial/mitigated, Equal Highs/Lows, sweep con rientro, Order Block con retest e invalidazione; zone persistite (`smc_zones`, migrazione 0004), eventi `smc` con versione `smc-1`, API `/analysis/smc/*`, grafico canvas con rettangoli, linee, marker, legenda e interruttori. Regole matematiche in `docs/smc.md`. **Verificato:** 112 test pytest totali (37 nuovi: scenari con risultati derivati a mano, casi al limite, no-lookahead su prefissi, determinismo, persistenza con avanzamento di stato su Postgres), ruff/mypy strict OK, rendering del grafico in Chromium con dati sintetici (schermata controllata a vista). Bug reali trovati dai test e corretti: versione parametri SMC salvata come `ta-1`. **NON verificato:** comportamento su dati reali (feed non collegato, vedi Fase 2); parametri `smc-1` non ottimizzati né validati (il valore predittivo si misura col backtest, Fase 6); su timeframe bassi la densità di zone può risultare alta (filtri e interruttori nel grafico); nessuna prova su smartphone reale. |
| 2026-11-26 | 5 – Flussi (Smart Money Flow) | Volume, delta/CVD **stimati**, volume profile/POC/HVN/LVN (stima), anomalie di volume, pressione buy/sell (bolle verdi/rosse con tooltip), accumulazione/distribuzione (interpretazione), matrice di disponibilità, **COT reale CFTC** (oro COMEX) con OI settimanale. Footprint e Bid/Ask Imbalance **non disponibili** con i dati spot/CFD e dichiarati tali; Open Interest solo settimanale (COT). Ogni evento riporta `quality` (osservato/stima/interpretazione); mai confuso volume tick con volume COMEX. Dettagli in `docs/flow.md`; migrazione 0005. **Verificato:** 137 test pytest totali; il COT è verificato su **dati reali CFTC** (60 settimane: identità dell'OI e coerenza delle variazioni), pannello COT in Chromium con dati reali; bolle, tooltip, profilo e CVD in Chromium con dati **sintetici** dichiarati. Ambiente: aggiunto l'host `publicreporting.cftc.gov` (nuovo ambiente `ggg-davicash`). **NON verificato:** flussi su dati di mercato reali (il feed prezzi non è ancora collegato); le soglie `flow-1` non sono validate; con Twelve Data non c'è volume (bolle da range/ATR, profilo da tempo a prezzo); l'invio dell'engine del COT ogni 6 ore non è stato osservato in esecuzione continua. |
| 2026-11-26 | 6 – Segnali, rischio, notizie, Telegram, dashboard, backtest, produzione | Motore segnali (punteggio per famiglie con pesi documentati, veto, «NESSUNA OPERAZIONE»), motore del rischio (SL/TP/dimensione/protezioni), simulazione e backtest condivisi con il live, notizie (calendario reale ForexFactory, filtro 15/15 con finestre estese), Telegram con outbox/dedupe/validità, apprendimento con approvazione esplicita, autenticazione e log accessi, dashboard a 9 pagine, orchestrazione engine, backup/ripristino, Compose rinforzato, documentazione completa in `docs/`. **Verificato:** 256 test pytest, ruff/mypy strict, e2e Chromium (iPhone) su 9 pagine, backup→ripristino su Postgres locale, calendario e COT su dati reali. **NON verificato:** feed prezzi reale, build/avvio Docker, Telegram reale, VPS/HTTPS, iPhone reale, funzionamento continuo 24/7, backtest su storico reale, redditività. Dettagli in `docs/RELEASE_REPORT.md`. |
| 2026-11-27 | 7.1 – Aggiornamento avanzato, Fase 1: spread live | Modulo puro `analysis/spread.py` (spread = ask−bid da quotazioni reali; punti e pip; baseline = mediana; stati normale/elevato/critico/in costruzione/non disponibile; allargamenti improvvisi; massimo e medio per giornata di trading), tabella `spread_stats` (migrazione 0007), integrazione nel feed e nel filtro del rischio (**corretto un buco preesistente**: la mediana dello spread non veniva mai passata al filtro, quindi il blocco «spread anomalo» non scattava), endpoint `/market/spread`, riquadro SPREAD nella dashboard. **Testato:** 22 test nuovi (suite 278 OK), e2e Playwright su telefono (`e2e/spread.e2e.js`). **Dipende dal provider:** con Twelve Data non esistono bid/ask → «n/d» dichiarato; lo spread reale richiede OANDA (token non ancora funzionante in questo ambiente). |
| 2026-11-27 | 7.2 – Aggiornamento avanzato, Fase 2: Time-Decay | Scadenza dei segnali in attesa a **candele** del timeframe (configurabile, mercato chiuso non conta), TP1 raggiunto senza ingresso → INVALIDATO, liquidità-obiettivo raggiunta senza ingresso → LIQUIDITÀ CONSUMATA, nuovi stati e storico con motivo, pannello «Segnali in attesa» nella pagina LIVE, scheda Time-Decay nelle impostazioni avanzate. Integrato in `simulate()` (live == backtest). **Corretto un difetto preesistente** del simulatore (ordine attraversato e fermato nella stessa barra veniva annullato senza perdita) → `strategy-2`. **Testato:** 20 test nuovi (suite 298 OK), e2e Playwright su telefono (`e2e/time_decay.e2e.js`, 15 controlli). Migrazione 0008. Non verificato: comportamento su dati di mercato reali. |
| 2026-11-27 | 7.3 – Aggiornamento avanzato, Fase 3: sessioni di mercato (LIVE CHRONO) | Modulo puro `analysis/sessions.py` (Tokyo/Londra/New York, Killzone, overlap, apertura mercati europeo/americano, Midnight/giornaliera/settimanale; ora legale via `zoneinfo`), endpoint `/analysis/sessions` e `/analysis/institutional`, disegno sul grafico (fasce, linee verticali con orari, H/L e range di sessione, strisce Killzone), pulsante ON/OFF immediato e persistente, pannello sessioni, scheda «Flussi istituzionali» con solo COT CFTC e l'elenco di ciò che non è disponibile. **Testato:** 17 test pytest nuovi (suite 315 OK) + e2e Playwright su telefono (`e2e/sessions.e2e.js`, 25 controlli). Orari/Killzone convenzionali e non validati. Non verificato: grafico con candele reali del provider. |
| 2026-11-27 | 7.4 – Aggiornamento avanzato, Fase 4: Fibonacci interattivo | Strumento Fibonacci Retracement sul grafico LIVE: pulsante «Fib» (disegno a due punti con tocco o trascinamento), 9 livelli (0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.618) con linea, percentuale, prezzo e colore; spostamento, modifica indipendente dei due ancoraggi, più strumenti (max 20), eliminazione (Elimina/Elimina tutti/Canc/Esc), persistenza nel browser con validazione dei dati. Indipendente dagli indicatori automatici. Solo frontend (`web/fib.js`, `web/chart.js`, `web/pages1.js`). **Testato:** 7 test Node + e2e Playwright su telefono (`e2e/fib.e2e.js`, 34 controlli; colori dei livelli verificati sui pixel). Suite backend 315 OK e altri e2e invariati (nessuna regressione). Limiti: strumenti salvati solo nel browser; punti vincolati alla finestra visibile. |
| 2026-11-27 | 7.5 – Aggiornamento avanzato, Fase 5: RADAR (backend) | Moduli puri `radar/` (livelli HTF PDH/PDL/PWH/PWL/Midnight Open con stato «consumato», bias MTF con allineamento, regime e percentile ATR, correlazione DXY/US10Y sui rendimenti con divergenze, slippage, snapshot deterministici, costi, circuit breaker, MAE/MFE, Walk-Forward Gate), **integrati in `decide()`** (penalità/blocchi spiegati, nessun bonus, stessa funzione per live e backtest), API `/radar`, `/radar/excursions`, `/radar/snapshots`, `/radar/walkforward`, provider macro Twelve Data (non verificato), circuit breaker con evento, notifica e annullamento degli ordini non eseguiti, split lotti **40/40/20**, break-even netto, MAE/MFE nel simulatore. Migrazione 0009. **Testato:** 62 test nuovi (suite 377 OK, live == backtest con Radar attivo). **Non verificato:** DXY/US10Y con dati reali, slippage reale, Walk-Forward su storico reale. L'interfaccia della pagina RADAR è la Fase 6. |
| 2026-11-27 | 7.6 – Aggiornamento avanzato, Fase 6: pagina RADAR, livelli HTF sul grafico, impostazioni, demo | Sezione **RADAR** (otto moduli A-H in griglia responsive 1/2/3 colonne, riquadri compatti ed espandibili, grafici in miniatura, aggiornamento automatico, stati «n/d»/«in attesa di collegamento» dichiarati), strato **Livelli HTF** sul grafico LIVE (PDH/PDL/PWH/PWL, liquidità consumata attenuata), schede **Radar**, **Gestione trade** (split lotti, break-even netto) e Time-Decay nelle impostazioni, demo pubblica rigenerata con tutte le novità (dati simulati dichiarati), tabella dei flussi istituzionali resa compatta (sborda­va su telefono con il COT presente), categoria COT «non_reportable» tradotta, Radar robusto ai dati incompleti (errore 500 trovato con i dati della demo). **Testato:** 378 test backend, 7 test Node, e2e su telefono: spread 12, Time-Decay 15, sessioni 25, Fibonacci 34, Radar 46, demo 41 (overflow su tutte le 10 pagine). CI: aggiunto job `web-unit`. **Non verificato:** feed reale, DXY/US10Y reali, slippage reale, Walk-Forward su storico reale, iPhone vero, Docker/VPS. |
