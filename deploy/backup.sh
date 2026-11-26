#!/bin/sh
# Backup giornaliero del database DAVICASH (pg_dump compresso) con rotazione.
# Variabili: PGHOST PGUSER PGPASSWORD PGDATABASE BACKUP_DIR (default /backups) KEEP_DAYS (default 14) INTERVAL_S (se >0: ciclo continuo)
set -eu
BACKUP_DIR="${BACKUP_DIR:-/backups}"
KEEP_DAYS="${KEEP_DAYS:-14}"
mkdir -p "$BACKUP_DIR"
do_backup() {
  ts=$(date -u +%Y-%m-%dT%H%M%SZ)
  tmp="$BACKUP_DIR/.davicash-$ts.sql.gz.part"
  out="$BACKUP_DIR/davicash-$ts.sql.gz"
  if pg_dump --no-owner --no-privileges "$PGDATABASE" | gzip -9 > "$tmp"; then
    if gzip -t "$tmp" && [ -s "$tmp" ]; then
      mv "$tmp" "$out"
      echo "backup ok: $out ($(wc -c < "$out") byte)"
    else
      echo "backup NON valido, scartato" >&2; rm -f "$tmp"; return 1
    fi
  else
    echo "pg_dump fallito" >&2; rm -f "$tmp"; return 1
  fi
  find "$BACKUP_DIR" -maxdepth 1 -name 'davicash-*.sql.gz' -mtime +"$KEEP_DAYS" -exec rm -f {} + || true
}
if [ "${INTERVAL_S:-0}" -gt 0 ]; then
  while true; do do_backup || echo "ciclo backup fallito: riprovo al prossimo intervallo" >&2; sleep "$INTERVAL_S"; done
else
  do_backup
fi
