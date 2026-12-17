#!/usr/bin/env bash
# Copyright (c) 2026 Cooper81 - MIT License
#
# Removes Denn's Hub from the Raspberry Pi.
#   sudo ./uninstall.sh            # keeps /etc/dennshub (your config) and installed packages
#   sudo ./uninstall.sh --purge    # also removes config, data and the dennshub user
set -euo pipefail

PURGE=0
for arg in "$@"; do
  case "$arg" in
    --purge)   PURGE=1 ;;
    -h|--help) sed -n '5,7p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *)         echo "Unbekannte Option: $arg" >&2; exit 2 ;;
  esac
done
[[ $EUID -eq 0 ]] || { echo "Bitte mit sudo starten." >&2; exit 1; }

for unit in dennshub-update.timer dennshub-update.path dennshub-system.path; do
  systemctl disable --now "$unit" 2>/dev/null || true
  rm -f "/etc/systemd/system/$unit"
done
for unit in dennshub-kiosk dennshub dennshub-update dennshub-system; do
  systemctl disable --now "$unit.service" 2>/dev/null || true
  rm -f "/etc/systemd/system/$unit.service"
done
systemctl daemon-reload
systemctl set-default multi-user.target >/dev/null 2>&1 || true
rm -rf /opt/dennshub

if [[ $PURGE -eq 1 ]]; then
  rm -rf /etc/dennshub /var/lib/dennshub
  id -u dennshub >/dev/null 2>&1 && userdel dennshub || true
  echo "Denn's Hub wurde vollstaendig entfernt."
else
  echo "Denn's Hub wurde entfernt. Konfiguration bleibt in /etc/dennshub (mit --purge loeschen)."
fi
