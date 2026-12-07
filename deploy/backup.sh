#!/bin/bash
# Sauvegarde quotidienne de la base coopeV3 (à installer dans /usr/local/sbin, lancé par cron en root).
# Garde 30 sauvegardes quotidiennes et 12 mensuelles dans /var/backups/coope.
set -euo pipefail
umask 077
DIR=/var/backups/coope
mkdir -p "$DIR/daily" "$DIR/monthly"
TS=$(date +%Y%m%d-%H%M%S)
F="$DIR/daily/coopeV3-$TS.sql.gz"
mysqldump --single-transaction --routines --triggers --events --hex-blob \
    --default-character-set=utf8mb4 --databases coopeV3 | gzip -9 > "$F.tmp"
gunzip -t "$F.tmp"
zcat "$F.tmp" | tail -1 | grep -q "Dump completed" || { echo "dump incomplet" >&2; exit 1; }
mv "$F.tmp" "$F"
[ "$(date +%d)" = "01" ] && cp "$F" "$DIR/monthly/"
find "$DIR/daily" -name 'coopeV3-*.sql.gz' -mtime +30 -delete
find "$DIR/monthly" -name 'coopeV3-*.sql.gz' -mtime +370 -delete
