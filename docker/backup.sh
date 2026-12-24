#!/bin/sh
# Backs up the database once a day and keeps the newest BACKUP_KEEP files.
# Only files named ifi_auto_*.dump are ever deleted.
umask 077
DIR=/backups
KEEP="${BACKUP_KEEP:-14}"
case "$KEEP" in ''|0|*[!0-9]*) echo "BACKUP_KEEP must be a whole number above 0" >&2; exit 1 ;; esac

while true; do
    # The computer is not always on, so look at the age of the last backup instead of the clock.
    if [ -z "$(find "$DIR" -maxdepth 1 -name 'ifi_auto_*.dump' -mmin -1430)" ]; then
        name="ifi_auto_$(date -u +%Y-%m-%d_%H%M%S).dump"
        # A backup gets its real name only when it is complete and readable.
        # Single trades are many and are deleted after a few days anyway, so only their results are saved.
        if pg_dump -Fc --exclude-table-data='*trade_flow_observations' -f "$DIR/unfinished.tmp" && pg_restore --list "$DIR/unfinished.tmp" > /dev/null \
            && mv "$DIR/unfinished.tmp" "$DIR/$name"; then
            echo "Saved $name"
            ls -1 "$DIR"/ifi_auto_*.dump | sort -r | tail -n +"$((KEEP + 1))" | while read -r old; do
                rm -f -- "$old" && echo "Deleted old backup $(basename "$old")"
            done
        else
            rm -f "$DIR/unfinished.tmp"
            echo "Backup failed; trying again in 10 minutes" >&2
        fi
    fi
    sleep 600 &
    wait $!
done
