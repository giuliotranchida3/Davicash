# Configurazione Telegram

1. In Telegram apri **@BotFather** → `/newbot` → scegli nome e username → copia il **token** (formato `123456:ABC…`).
2. Apri una chat con il tuo bot e scrivi `/start`. Per un gruppo: aggiungi il bot al gruppo.
3. Ricava il **chat id**: apri `https://api.telegram.org/bot<TOKEN>/getUpdates` nel browser dopo aver scritto al bot; cerca `"chat":{"id":…}` (per i gruppi è negativo).
4. Nel file `.env` del server: `TELEGRAM_BOT_TOKEN=…` e `TELEGRAM_CHAT_ID=…`; poi `docker compose up -d`.
5. Dashboard → Impostazioni → Notifiche → «Invia messaggio di prova».

**Sicurezza:** il token sta solo in `.env` (permessi 600, mai nel repository); DAVICASH non lo scrive nei log né negli errori. Se il token è stato esposto, rigeneralo con `/revoke` di BotFather.

**Categorie:** nuovo segnale BUY/SELL, in avvicinamento, ingresso, TP1/TP2/TP3, Stop Loss, annullato, cambio di struttura (CHoCH su M15+), volatilità anomala (range ≥ 3 ATR), notizie importanti (30 min prima), problemi di connessione. Ognuna si attiva/disattiva dalle Impostazioni.
**Affidabilità:** le notifiche vanno in una coda nel database (nessuna perdita al riavvio), con retry/backoff e senza duplicati. Prima dell'invio di un nuovo segnale DAVICASH verifica che sia **ancora in attesa di ingresso e non scaduto**; le notifiche obsolete (>30 min) vengono scartate.
