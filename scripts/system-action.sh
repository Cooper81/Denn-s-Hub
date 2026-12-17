#!/usr/bin/env bash
# Runs as root (dennshub-system.service, started by dennshub-system.path when the hub writes system.request).
# Only three fixed actions are possible; the request file is read, deleted and never executed.
set -u
REQ=/var/lib/dennshub/system.request
[[ -f "$REQ" && ! -L "$REQ" ]] || exit 0
ACTION="$(head -c 32 "$REQ" | tr -d '[:space:]')"
rm -f "$REQ"
case "$ACTION" in
  restart-hub) systemctl restart dennshub.service ;;
  reboot)      systemctl reboot ;;
  poweroff)    systemctl poweroff ;;
  *)           echo "unbekannte Aktion" >&2; exit 1 ;;
esac
