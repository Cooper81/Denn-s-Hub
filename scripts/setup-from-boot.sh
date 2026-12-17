#!/usr/bin/env bash
# Copyright (c) 2026 Cooper81 - MIT License
# Applies /boot/firmware/dennshub-setup.txt (filled in on a PC after flashing): user + password, SSH, Wi-Fi.
# Runs at every boot (dennshub-setup.service) but does nothing unless the file holds values. After a successful
# setup the credentials are removed from the file again. The log never contains passwords.
set -u
SETUP="${DENNSHUB_SETUP:-/boot/firmware/dennshub-setup.txt}"
LOG="${DENNSHUB_SETUP_LOG:-/boot/firmware/dennshub-setup.log}"
NMDIR="${DENNSHUB_NM_DIR:-/etc/NetworkManager/system-connections}"
TEMPLATE="${DENNSHUB_SETUP_TEMPLATE:-/opt/dennshub/scripts/dennshub-setup.template.txt}"
DRY="${DENNSHUB_DRYRUN:-0}"

[ -f "$SETUP" ] || exit 0

declare -A C=()
while IFS= read -r line || [ -n "$line" ]; do
  line="${line%$'\r'}"
  case "$line" in ''|'#'*) continue ;; esac
  [[ "$line" == *=* ]] || continue
  key="${line%%=*}"; val="${line#*=}"
  key="$(printf '%s' "$key" | tr -d '[:space:]' | tr '[:lower:]' '[:upper:]')"
  val="${val#"${val%%[![:space:]]*}"}"; val="${val%"${val##*[![:space:]]}"}"
  C[$key]="$val"
done < "$SETUP"

NAME="${C[USER]:-}"; PASS="${C[PASSWORD]:-}"
SSID="${C[WIFI_SSID]:-}"; PSK="${C[WIFI_PASSWORD]:-}"; CC="${C[WIFI_COUNTRY]:-DE}"
SSH="$(printf '%s' "${C[SSH]:-no}" | tr '[:upper:]' '[:lower:]')"; KEY="${C[SSH_KEY]:-}"

[ -n "$NAME$SSID" ] || exit 0   # nothing filled in: nothing to do

: > "$LOG" 2>/dev/null || LOG=/dev/null
say() { printf '%s\n' "$*" >> "$LOG"; }
FAILED=0
fail() { say "FEHLER: $*"; FAILED=1; }
act() { # act "description" cmd args...  (never put secrets in the arguments)
  local what="$1"; shift
  if [ "$DRY" = 1 ]; then say "[test] $what"; return 0; fi
  # timeout: this runs early in the boot, a command must never be able to block it
  if timeout 30 "$@" >/dev/null 2>&1; then say "ok: $what"; else say "FEHLER: $what"; FAILED=1; fi
}
say "Denn's Hub Einrichtung $(date '+%F %T')"

# ---- user + password ----
if [ -n "$NAME" ]; then
  if ! [[ "$NAME" =~ ^[a-z_][a-z0-9_-]{0,30}$ ]]; then
    fail "USER: nur Kleinbuchstaben, Ziffern, - und _ (max. 31 Zeichen)"
  elif [ "${#PASS}" -lt 8 ]; then
    fail "PASSWORD: mindestens 8 Zeichen"
  else
    if [ "$DRY" = 1 ]; then
      say "[test] Benutzer $NAME einrichten"
    else
      if id -u "$NAME" >/dev/null 2>&1; then
        say "ok: Benutzer $NAME gibt es schon"
      elif id -u pi >/dev/null 2>&1; then
        act "Benutzer pi in $NAME umbenennen" usermod -l "$NAME" pi
        act "Gruppe pi in $NAME umbenennen" groupmod -n "$NAME" pi
        act "Home-Ordner nach /home/$NAME verschieben" usermod -d "/home/$NAME" -m "$NAME"
      else
        act "Benutzer $NAME anlegen" useradd -m -s /bin/bash -G sudo,video,audio,input,netdev,plugdev,users "$NAME"
      fi
      if printf '%s:%s\n' "$NAME" "$PASS" | chpasswd 2>/dev/null; then say "ok: Passwort gesetzt"; else fail "Passwort konnte nicht gesetzt werden"; fi
      rm -f /etc/sudoers.d/010_pi-nopasswd   # sudo asks for the password
    fi
    # ---- SSH ----
    if [ "$SSH" = yes ]; then
      # only "enable" (no --now, no waiting): ssh starts after the network, which itself waits for this script - starting
      # it here would block both. --no-block queues the start for later in this boot.
      act "SSH einschalten" systemctl enable ssh
      [ "$DRY" = 1 ] || timeout 10 systemctl --no-block start ssh >/dev/null 2>&1
      if [ -n "$KEY" ]; then
        if [[ "$KEY" =~ ^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp[0-9]+)\ [A-Za-z0-9+/=]+(\ .*)?$ ]]; then
          if [ "$DRY" = 1 ]; then say "[test] SSH-Schluessel eintragen"; else
            home="$(getent passwd "$NAME" | cut -d: -f6)"
            install -d -m 700 -o "$NAME" -g "$NAME" "$home/.ssh" && printf '%s\n' "$KEY" >> "$home/.ssh/authorized_keys" \
              && chown "$NAME:$NAME" "$home/.ssh/authorized_keys" && chmod 600 "$home/.ssh/authorized_keys" && say "ok: SSH-Schluessel eingetragen"
          fi
        else
          fail "SSH_KEY: sieht nicht wie ein oeffentlicher Schluessel aus"
        fi
      fi
    else
      say "SSH bleibt aus (SSH=yes eintragen, um ihn zu nutzen)"
    fi
  fi
fi

# ---- Wi-Fi ----
if [ -n "$SSID" ]; then
  if ! [[ "$CC" =~ ^[A-Za-z]{2}$ ]]; then
    fail "WIFI_COUNTRY: 2 Buchstaben, z. B. DE"
  elif [ -n "$PSK" ] && { [ "${#PSK}" -lt 8 ] || [ "${#PSK}" -gt 63 ]; }; then
    fail "WIFI_PASSWORD: 8 bis 63 Zeichen"
  else
    mkdir -p "$NMDIR"
    conn="$NMDIR/dennshub-wifi.nmconnection"
    {
      printf '[connection]\nid=dennshub-wifi\nuuid=%s\ntype=wifi\nautoconnect=true\n\n' "$(cat /proc/sys/kernel/random/uuid 2>/dev/null || echo 5b1d0b6e-3f0a-4c55-9f0e-5c2d7a1e9a11)"
      printf '[wifi]\nmode=infrastructure\nssid=%s\n\n' "$SSID"
      [ -n "$PSK" ] && printf '[wifi-security]\nkey-mgmt=wpa-psk\npsk=%s\n\n' "$PSK"
      printf '[ipv4]\nmethod=auto\n\n[ipv6]\nmethod=auto\n'
    } > "$conn" && chmod 600 "$conn" && say "ok: WLAN $SSID eingerichtet" || fail "WLAN-Datei konnte nicht geschrieben werden"
    if [ "$DRY" != 1 ]; then
      command -v raspi-config >/dev/null && timeout 20 raspi-config nonint do_wifi_country "$(printf '%s' "$CC" | tr '[:lower:]' '[:upper:]')" >/dev/null 2>&1
      timeout 10 rfkill unblock wifi >/dev/null 2>&1
      timeout 10 nmcli connection reload >/dev/null 2>&1
    fi
  fi
fi

# ---- clean up: no credentials stay in the file; on errors it stays so it can be corrected ----
if [ "$FAILED" -eq 0 ]; then
  if [ -f "$TEMPLATE" ]; then cp "$TEMPLATE" "$SETUP"; else : > "$SETUP"; fi
  say "Fertig. Die Zugangsdaten wurden aus dennshub-setup.txt entfernt."
else
  say "Nicht alles hat geklappt. Korrigiere dennshub-setup.txt und starte den Pi neu (die Datei wurde nicht geleert)."
fi
exit 0
