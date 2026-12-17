#!/usr/bin/env bash
# Copyright (c) 2026 Cooper81 - MIT License
# Runs once on the first boot of a flashed image (dennshub-firstboot.service, before the hub starts):
# gives this Pi its own pairing token. Nothing secret is stored in the image itself.
set -eu
CONF="${DENNSHUB_CONF:-/etc/dennshub/config.yaml}"
MARK="${DENNSHUB_MARK:-/etc/dennshub/firstboot}"
[ -f "$MARK" ] || exit 0

TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
if grep -qE '^  token: *("")? *(#.*)?$' "$CONF"; then
  sed -i "s/^  token: .*/  token: \"$TOKEN\"/" "$CONF"
fi
chown root:dennshub "$CONF" 2>/dev/null && chmod 640 "$CONF" || true

# The token is needed once to pair the Windows companion. It is placed on the boot partition (the small FAT part of
# the SD card, readable from any PC) and in the config file; delete the file after pairing.
BOOT="${DENNSHUB_BOOT:-/boot/firmware}"
[ -d "$BOOT" ] || BOOT=/boot
printf 'Denn'"'"'s Hub - Kopplungs-Token fuer den Windows-Companion:\n%s\n\nDiese Datei nach dem Koppeln loeschen.\nAuch zu finden mit:  sudo grep token /etc/dennshub/config.yaml\n' "$TOKEN" > "$BOOT/dennshub-token.txt" || true
rm -f "$MARK"
