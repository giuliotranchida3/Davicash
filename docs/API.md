# DAVICASH – Documentazione API

Generata automaticamente dall'applicazione (OpenAPI). Tutti gli endpoint, tranne `/health` e `/auth/login`, richiedono
`Authorization: Bearer <token>` quando l'autenticazione è attiva (produzione). Il WebSocket `/ws` accetta `?token=`.

- **GET `/analysis/events`** — Events · parametri: `timeframe`, `category`, `limit`
- **GET `/analysis/smc/chart`** — Smc Chart · parametri: `timeframe`, `limit`, `until`
- **GET `/analysis/smc/zones`** — Smc Zones · parametri: `timeframe`, `kind`, `state`, `limit`
- **GET `/analysis/snapshot`** — Snapshot
- **POST `/auth/login`** — Login · corpo: `password`
- **GET `/auth/me`** — Me
- **POST `/backtests`** — Start Backtest · corpo: `period`, `tf`, `start`, `end`, `label`
- **GET `/backtests`** — List Backtests
- **GET `/backtests/{rid}`** — Get Backtest · parametri: `rid`*, `trades`
- **GET `/flow/cot`** — Cot · parametri: `weeks`
- **GET `/flow/overview`** — Overview · parametri: `timeframe`, `bars`
- **GET `/flow/profile`** — Profile · parametri: `hours`
- **GET `/health`** — Health
- **GET `/journal`** — Journal · parametri: `limit`
- **POST `/learning/analyze`** — Analyze · corpo: `backtest_id`
- **GET `/learning/proposals`** — Proposals
- **POST `/learning/proposals/{pid}/approve`** — Approve · parametri: `pid`* · corpo: `confirm`, `force`
- **POST `/learning/proposals/{pid}/backtest`** — Backtest Proposal · parametri: `pid`* · corpo: `period`, `tf`, `start`, `end`, `oos_fraction`
- **POST `/learning/proposals/{pid}/reject`** — Reject · parametri: `pid`*
- **GET `/market/candles`** — Candles · parametri: `timeframe`, `limit`
- **GET `/market/price`** — Price
- **POST `/news/manual`** — News Manual · corpo: `title`, `ts`, `impact`, `status`, `category`, `source`, `url`
- **POST `/news/refresh`** — News Refresh
- **GET `/news/upcoming`** — News Upcoming · parametri: `hours`
- **GET `/notifications`** — List Notifications · parametri: `limit`
- **POST `/notifications/test`** — Notifications Test
- **GET `/settings`** — Get All Settings
- **PUT `/settings/mode`** — Put Mode · corpo JSON
- **PUT `/settings/notify`** — Put Notify · corpo JSON
- **PUT `/settings/{section}`** — Put Section · parametri: `section`* · corpo JSON
- **GET `/signals`** — List Signals · parametri: `status`, `limit`
- **GET `/signals/{sid}`** — Get Signal · parametri: `sid`*
- **POST `/signals/{sid}/cancel`** — Cancel Signal · parametri: `sid`*
- **GET `/stats`** — Stats · parametri: `days`, `timeframe`
- **GET `/summary`** — Summary
- **GET `/system/status`** — Status

`*` = obbligatorio. WebSocket: `GET /ws` (eventi `feed`, `analysis`, `signal`).

