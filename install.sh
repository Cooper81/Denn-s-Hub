#!/usr/bin/env bash
# Copyright (c) 2026 Cooper81 - MIT License
#
# Denn's Hub installer for Raspberry Pi OS (Bookworm, 64-bit). Safe to run again (idempotent).
#
#   sudo ./install.sh              # backend + touch kiosk (fullscreen dashboard on boot)
#   sudo ./install.sh --no-kiosk   # backend only (headless, use the browser of another device)
#   ./install.sh --image           # used when building the flashable image (inside a chroot, no services started)
set -euo pipefail

APP_USER=dennshub
APP_DIR=/opt/dennshub
CONF_DIR=/etc/dennshub
DATA_DIR=/var/lib/dennshub
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KIOSK=1
IMAGE=0

log()  { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
fail() { printf '\033[1;31mFehler: %s\033[0m\n' "$*" >&2; exit 1; }

for arg in "$@"; do
  case "$arg" in
    --no-kiosk) KIOSK=0 ;;
    --image)    IMAGE=1 ;;
    -h|--help)  sed -n '5,9p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *)          fail "Unbekannte Option: $arg" ;;
  esac
done

[[ $EUID -eq 0 ]]            || fail "Bitte mit sudo starten:  sudo ./install.sh"
command -v apt-get >/dev/null || fail "Nur Debian/Raspberry Pi OS wird unterstuetzt."
[[ -f "$SRC_DIR/firmware/requirements.txt" ]] || fail "Starte das Skript aus dem entpackten Projektordner."

# image build: the packages come from the image stage, and nothing is started inside the chroot
sc() { [[ $IMAGE -eq 1 ]] || systemctl "$@"; }

if [[ $IMAGE -eq 0 ]]; then
  log "Pakete installieren"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  PKGS=(python3 python3-venv python3-pip rsync curl)
  if [[ $KIOSK -eq 1 ]]; then
    if apt-cache show chromium >/dev/null 2>&1; then PKGS+=(chromium); else PKGS+=(chromium-browser); fi
    PKGS+=(cage wlr-randr wlrctl)
    PKGS+=(libmpv2 libsecret-1-0 gnome-keyring dbus)   # for Denn's IPTV (video, saved logins)
  fi
  apt-get install -y -qq --no-install-recommends "${PKGS[@]}"
fi

log "Benutzer und Ordner"
if ! id -u "$APP_USER" >/dev/null 2>&1; then
  useradd --system --create-home --home-dir "$DATA_DIR" --shell /usr/sbin/nologin "$APP_USER"
fi
usermod -aG video,input,render,audio,tty "$APP_USER"
install -d -o "$APP_USER" -g "$APP_USER" "$DATA_DIR"
install -d "$APP_DIR" "$CONF_DIR"

log "Firmware nach $APP_DIR kopieren"
rsync -a --delete --exclude '.venv' --exclude '__pycache__' --exclude '*.pyc' \
  "$SRC_DIR/firmware/" "$APP_DIR/firmware/"
rsync -a --delete "$SRC_DIR/scripts/" "$APP_DIR/scripts/"
chmod +x "$APP_DIR"/scripts/*.sh

log "Python-Umgebung einrichten"
[[ -x "$APP_DIR/venv/bin/python" ]] || python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/firmware/requirements.txt"

if [[ ! -f "$CONF_DIR/config.yaml" ]]; then
  log "Konfiguration anlegen"
  cp "$SRC_DIR/firmware/config.example.yaml" "$CONF_DIR/config.yaml"
  if [[ $IMAGE -eq 1 ]]; then
    # every flashed Pi gets its own token on first boot (see dennshub-firstboot.service), never one from the image
    NEW_TOKEN=""
    touch "$CONF_DIR/firstboot"
  else
    TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
    sed -i "s/^  token: .*/  token: \"$TOKEN\"/" "$CONF_DIR/config.yaml"
    NEW_TOKEN="$TOKEN"
  fi
else
  log "Vorhandene Konfiguration bleibt unveraendert"
  NEW_TOKEN=""
fi
chown root:"$APP_USER" "$CONF_DIR/config.yaml"
chmod 640 "$CONF_DIR/config.yaml"
[[ -f "$CONF_DIR/kiosk.env" ]] || install -m 644 "$SRC_DIR/packaging/kiosk.env" "$CONF_DIR/kiosk.env"

log "Dienste einrichten"
install -m 644 "$SRC_DIR/packaging/systemd/dennshub.service" /etc/systemd/system/dennshub.service
for unit in dennshub-update.service dennshub-update.timer dennshub-update.path dennshub-system.service dennshub-system.path dennshub-firstboot.service dennshub-setup.service dennshub-audio.service; do
  install -m 644 "$SRC_DIR/packaging/systemd/$unit" "/etc/systemd/system/$unit"
done
sc daemon-reload
systemctl enable dennshub.service >/dev/null
sc restart dennshub.service
# daily update check (10:00) and "update now" requests from the hub / Windows companion
if [[ $IMAGE -eq 1 ]]; then
  systemctl enable dennshub-update.timer dennshub-update.path dennshub-system.path dennshub-firstboot.service dennshub-setup.service dennshub-audio.service >/dev/null
else
  systemctl enable --now dennshub-update.timer dennshub-update.path >/dev/null
  systemctl enable dennshub-audio.service >/dev/null   # sound to the HDMI monitor, decided at every boot
  # restart / reboot / power off requests from the editor (Windows companion)
  systemctl enable --now dennshub-system.path >/dev/null
fi

if [[ $KIOSK -eq 1 ]]; then
  install -m 644 "$SRC_DIR/packaging/systemd/dennshub-kiosk.service" /etc/systemd/system/dennshub-kiosk.service
  sc daemon-reload
  systemctl set-default graphical.target >/dev/null
  bash "$APP_DIR/scripts/setup-audio.sh" || true   # monitor speakers via HDMI
  systemctl enable dennshub-kiosk.service >/dev/null
fi

if [[ $IMAGE -eq 1 ]]; then
  log "Image-Modus: fertig (Dienste starten beim ersten Start des Pi)"
  exit 0
fi

log "Healthcheck"
if "$APP_DIR/scripts/healthcheck.sh"; then
  echo "Backend laeuft."
else
  echo "Backend antwortet nicht. Logs:  journalctl -u dennshub -n 50" >&2
  exit 1
fi

HOST="$(hostname)"
echo
printf '\033[1;32mFertig.\033[0m  Denn'"'"'s Hub erreichbar unter  http://%s.local:8080\n' "$HOST"
if [[ -n "$NEW_TOKEN" ]]; then
  echo "Kopplungs-Token fuer den Windows-Companion (nur jetzt angezeigt, steht auch in $CONF_DIR/config.yaml):"
  echo "  $NEW_TOKEN"
fi
if [[ $KIOSK -eq 1 ]]; then
  echo "Starte jetzt neu, damit das Touch-Display im Vollbild startet:  sudo reboot"
fi
