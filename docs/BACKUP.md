# Guida al backup e al ripristino

- Il servizio `backup` esegue `pg_dump` compresso **ogni 24 ore** in `./backups/davicash-<data>.sql.gz` e conserva gli ultimi `BACKUP_KEEP_DAYS` (14) giorni. Ogni file viene validato (`gzip -t`) prima di essere accettato.
- Verifica: Impostazioni → *Stato del sistema* mostra ultimo backup, età e dimensione.
- Backup manuale: `docker compose exec backup sh -c 'INTERVAL_S=0 sh /backup.sh'`
- **Copia fuori dal server** (consigliato, i backup sul solo VPS non proteggono da un guasto del VPS): es. `rclone`/`rsync` verso un object storage, schedulato con cron.
- Ripristino (sovrascrive il database):
```bash
docker compose stop engine api
docker compose run --rm -v $PWD/backups:/backups -e PGHOST=db -e PGUSER=$POSTGRES_USER -e PGPASSWORD=$POSTGRES_PASSWORD -e PGDATABASE=$POSTGRES_DB \
  --entrypoint sh backup /restore.sh /backups/davicash-XXXX.sql.gz   # montare deploy/restore.sh come /restore.sh
docker compose up -d
```
- **Provalo:** un backup mai ripristinato non è un backup. Lo script è stato provato su un database locale (dump → ripristino su database nuovo → stesse tabelle e dati).
