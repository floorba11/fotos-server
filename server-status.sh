#!/usr/bin/env bash
# Misst auf dem Server Speicher und Sicherung und gibt "schlüssel=wert" aus. Ändert nichts.
# Die Überwachung (.github/workflows/ueberwachung.yml) schickt die Datei per SSH: ssh vm 'bash -s' < server-status.sh
# Fehlt ein Wert, konnte er nicht gemessen werden; ueberwachung.py meldet das als Problem.
set -uo pipefail

# Belegung in Prozent; timeout, weil df bei einer hängenden Netzwerk-Einhängung sonst ewig wartet
belegt() { timeout 30 df -P "$1" 2>/dev/null | awk 'NR==2 { sub("%", "", $5); print $5 }'; }

echo "domain=$(. ~/fotos-web/.env >/dev/null 2>&1; echo "${DOMAIN:-}")"
echo "disk=$(belegt "$HOME/fotos")"
mountpoint -q /mnt/fotos && echo "storagebox=$(belegt /mnt/fotos)"

# Immich legt jede Nacht um 2 Uhr einen Datenbank-Dump unter /data/backups ab (auf dem Server: UPLOAD_LOCATION/backups).
# Alter des neusten Dumps in Stunden; Dateien unter 10 KB sind leer oder abgebrochen und zählen nicht.
neuste=$(timeout 30 docker exec immich_server find /data/backups -name '*.sql.gz' -size +10k -printf '%T@\n' 2>/dev/null | sort -n | tail -1)
[ -n "$neuste" ] && echo "sicherung=$(( ($(date +%s) - ${neuste%.*}) / 3600 ))"
exit 0
