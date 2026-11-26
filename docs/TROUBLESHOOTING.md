# Risoluzione dei problemi

| Sintomo | Causa probabile | Cosa fare |
|---|---|---|
| Banner **DISCONNESSO / FEED INTERROTTO** | provider non raggiungibile, chiave errata (401), limite richieste (429) | `docker compose logs engine --tail 100`; controlla chiave e limiti in PROVIDERS.md. Finché dura, **nessun segnale viene emesso** (voluto) |
| **DATI IN RITARDO** a mercato aperto | polling lento o festività non modellata (le festività non sono nel calendario di mercato) | attendi la riapertura; verifica `CANDLE_POLL_INTERVAL_S` e `FRESH_MAX_AGE_S` |
| **ENGINE NON RISPONDE** | processo `engine` fermo | `docker compose ps`, `docker compose restart engine`, guarda i log |
| API 503 «autenticazione non configurata» | mancano `ADMIN_PASSWORD_HASH` / `JWT_SECRET` (≥32 car.) | compila `.env` e `docker compose up -d` |
| Login: 429 | troppi tentativi (5 in 5 minuti) | attendi 5 minuti |
| «dati insufficienti» sui timeframe H4/D1 | storico non ancora scaricato | attendi il backfill o `python -m davicash.data.backfill --days 90` |
| Backtest «non eseguito: storico insufficiente / dati M1 insufficienti» | mancano candele reali per il periodo | esegui il backfill per il periodo richiesto: DAVICASH **non** inventa dati |
| Telegram: «non configurato» / notifiche in coda | token o chat id mancanti/errati | TELEGRAM.md; Impostazioni → «Invia messaggio di prova» |
| Nessun segnale da ore | è normale: DAVICASH non forza operazioni | Dashboard → punteggio e motivi di «NESSUNA OPERAZIONE» |
| Segnale bloccato: «limite di perdita giornaliero» | perdite simulate di oggi ≥ 2% | si sblocca alla nuova sessione (17:00 New York) o modifica il limite nelle Impostazioni |
| Disco pieno | log/backup | i log ruotano (10 MB × 5); riduci `BACKUP_KEEP_DAYS` |
| Dopo un riavvio del VPS | — | tutto riparte da solo; segnali, storico e coda notifiche sono nel database |

Log: `docker compose logs -f engine api` (JSON strutturato). Stato: `docker compose ps` e Impostazioni → Stato del sistema.
