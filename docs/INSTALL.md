# DAVICASH – Manuale di installazione (VPS Linux + Docker)

> DAVICASH opera **solo in simulazione** (analysis / paper). Il trading reale non esiste in questa versione.

## 1. Requisiti
- VPS Linux (Ubuntu 22.04/24.04 o Debian 12), **2 vCPU, 4 GB RAM, 20+ GB disco** (vedi COSTS.md).
- Un dominio (o sottodominio) che punti all'IP del VPS (record A), per l'HTTPS automatico.
- Docker Engine + plugin Compose v2.
- Una chiave del provider dati (Twelve Data gratuita, oppure OANDA practice) e, per le notifiche, un bot Telegram (TELEGRAM.md).

## 2. Preparazione del server (una tantum)
```bash
# aggiornamenti e firewall: solo SSH, HTTP e HTTPS aperti
sudo apt update && sudo apt -y upgrade
sudo apt -y install ufw fail2ban curl git
sudo ufw default deny incoming && sudo ufw allow OpenSSH && sudo ufw allow 80,443/tcp && sudo ufw enable
# Docker
curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker $USER   # poi riconnettersi
```
Consigli: accesso SSH solo con chiave (disattiva la password in `/etc/ssh/sshd_config`), utente non-root per DAVICASH, aggiornamenti di sicurezza automatici (`unattended-upgrades`).

## 3. Installazione
```bash
git clone <repository> davicash && cd davicash/davicash
cp .env.example .env && chmod 600 .env
nano .env          # compila le variabili (vedi sotto)
docker compose up -d --build
docker compose ps  # tutti i servizi devono risultare "healthy" / "running"
```
Variabili obbligatorie in `.env`:
| Variabile | Come ottenerla |
|---|---|
| `POSTGRES_PASSWORD` e `DATABASE_URL` | una password lunga e casuale (stessa nei due punti) |
| `DOMAIN` | il tuo dominio, es. `davicash.example.com` |
| `ADMIN_PASSWORD_HASH` | `docker compose run --rm api python -m davicash.core.hashpw` (chiede la password, almeno 12 caratteri) |
| `JWT_SECRET` | `openssl rand -hex 32` |
| `TWELVEDATA_API_KEY` (o OANDA) | PROVIDERS.md |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | TELEGRAM.md |

In produzione (`ENVIRONMENT=production`) l'API **rifiuta** le richieste se mancano `ADMIN_PASSWORD_HASH` o `JWT_SECRET` (fail-closed).

## 4. Primo avvio e verifiche
1. Apri `https://<dominio>` e accedi con la password: in alto devono comparire **PAPER**, **Connesso**, **Mercato aperto** (o chiuso nel weekend).
2. Impostazioni → *Stato del sistema*: database, engine, feed devono essere `ok`.
3. Il backfill iniziale (`BACKFILL_DAYS`, default 90) richiede alcuni minuti con il piano gratuito Twelve Data (limite 8 richieste/min). Finché lo storico non è sufficiente, i timeframe lunghi mostrano «dati insufficienti» e **non** vengono emessi segnali.
4. Impostazioni → Notifiche → «Invia messaggio di prova».
5. Verifica che esista un backup in `./backups` entro 24 ore (BACKUP.md).

## 5. Aggiornamento
```bash
git pull && docker compose up -d --build   # le migrazioni del database partono da sole (servizio "migrate")
```
I dati restano nel volume `pgdata`. Esegui un backup manuale prima di aggiornamenti importanti.

## 6. Avvio automatico e crash
Tutti i servizi hanno `restart: unless-stopped`: ripartono dopo un crash o un riavvio del VPS (Docker parte con il sistema: `sudo systemctl enable docker`). I health check di Docker (`docker compose ps`) segnalano engine fermo o API non risponde.

## 7. Sviluppo locale
`docker compose -f docker-compose.yml -f docker-compose.dev.yml up` pubblica API (8000) e DB (5432) solo in locale; `ENVIRONMENT=development` spegne l'autenticazione. Test: `cd backend && pip install -e ".[dev]" && pytest`.
