#!/usr/bin/env bash
# data/ mit restic verschlüsselt sichern; das Repository liegt im Ordner aus
# KOCHBUCH_BACKUP_DIR (mise.local.toml, nicht im Repo). Passwort: RESTIC_PASSWORD
# aus der Umgebung oder als Zeile RESTIC_PASSWORD=… in .env (trägt der Nutzer ein, Kopie im
# Passwortmanager - ohne Passwort ist die Sicherung wertlos).
#
#   backup-data.sh [backup] [--dry-run]   Schnappschuss, danach alte ausdünnen
#   backup-data.sh init                   Repository einmalig anlegen
#   backup-data.sh snapshots | check      Schnappschüsse zeigen / Repository prüfen
#   backup-data.sh restore <ziel> [...]   letzten Stand nach <ziel> holen (weitere Argumente an
#                                         restic, z. B. --include data/<buch>/recipes.csv; nie nach data/)
#
# Nur an ruhigen Punkten aufrufen, nie während eines Laufs.
set -euo pipefail
cd "$(dirname "$0")/.."

target="${KOCHBUCH_BACKUP_DIR:-}"
if [[ -z "$target" || ! -d "$target" ]]; then
    echo "Sicherungsordner fehlt: KOCHBUCH_BACKUP_DIR in mise.local.toml setzen, Ordner anlegen" >&2
    exit 1
fi
if [[ -z "${RESTIC_PASSWORD:-}" && -f .env ]]; then
    # nur diese eine Zeile, die übrigen Schlüssel bleiben außen vor
    RESTIC_PASSWORD="$(sed -n 's/^RESTIC_PASSWORD=//p' .env | tail -n 1)"
    RESTIC_PASSWORD="${RESTIC_PASSWORD%\"}"; RESTIC_PASSWORD="${RESTIC_PASSWORD#\"}"
    RESTIC_PASSWORD="${RESTIC_PASSWORD%\'}"; RESTIC_PASSWORD="${RESTIC_PASSWORD#\'}"
fi
if [[ -z "${RESTIC_PASSWORD:-}" ]]; then
    echo "RESTIC_PASSWORD fehlt - als Zeile RESTIC_PASSWORD=… in .env eintragen (und im Passwortmanager)" >&2
    exit 1
fi
export RESTIC_PASSWORD RESTIC_REPOSITORY="$target/restic"

command=backup
if [[ $# -gt 0 && "$1" != -* ]]; then
    command="$1"
    shift
fi
case "$command" in
    init) restic init ;;
    snapshots) restic snapshots ;;
    check) restic check ;;
    restore)
        if [[ $# -lt 1 ]]; then
            echo "restore braucht ein Zielverzeichnis" >&2
            exit 1
        fi
        restore_target="$1"
        shift
        restic restore latest --target "$restore_target" "$@"
        ;;
    backup)
        # activity.json ist nur die Statuszeile und ändert sich ständig
        restic backup data --exclude data/activity.json --tag kochbuch "$@"
        if [[ " $* " != *" --dry-run "* ]]; then
            # Aufbewahrung: die letzten 10 (mehrere Sicherungen an einem Buch-Tag), dann je Tag,
            # Woche, Monat, Jahr den letzten - gezählt werden Tage mit Sicherung, Pausen kosten nichts
            restic forget --tag kochbuch --keep-last 10 --keep-daily 14 --keep-weekly 8 \
                --keep-monthly 24 --keep-yearly 5 --prune
        fi
        ;;
    *) echo "unbekannt: $command (backup, init, snapshots, check, restore)" >&2; exit 1 ;;
esac
