#!/bin/sh
# Ripristino da un backup: ./restore.sh /backups/davicash-XXXX.sql.gz  (ATTENZIONE: sovrascrive il database di destinazione)
# Variabili: PGHOST PGUSER PGPASSWORD PGDATABASE. Fermare engine e api prima del ripristino.
set -eu
[ $# -eq 1 ] || { echo "uso: $0 <file.sql.gz>" >&2; exit 2; }
gzip -t "$1" || { echo "file di backup corrotto" >&2; exit 1; }
psql -v ON_ERROR_STOP=1 -d "$PGDATABASE" -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
gunzip -c "$1" | psql -v ON_ERROR_STOP=1 -d "$PGDATABASE"
echo "ripristino completato su $PGDATABASE"
