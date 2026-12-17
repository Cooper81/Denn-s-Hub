#!/usr/bin/env bash
# Copyright (c) 2026 Cooper81 - MIT License
# Started by cage (see dennshub-kiosk.service): shows the hub UI fullscreen in Chromium.
set -u

[ -f /etc/dennshub/kiosk.env ] && . /etc/dennshub/kiosk.env

PORT="${DENNSHUB_PORT:-8080}"
URL="${DENNSHUB_URL:-http://127.0.0.1:${PORT}/?kiosk=1}"
PROFILE="${DENNSHUB_PROFILE:-/var/lib/dennshub/chromium}"
BROWSER="$(command -v chromium || command -v chromium-browser || true)"
[ -n "$BROWSER" ] || { echo "Chromium nicht gefunden" >&2; exit 1; }

# Optional screen rotation: normal | 90 | 180 | 270
ROT="${DENNSHUB_ROTATION:-normal}"
if [ "$ROT" != "normal" ] && [ "$ROT" != "0" ] && command -v wlr-randr >/dev/null; then
  (
    sleep 2
    OUT="$(wlr-randr | awk '/^[^ ]/ {print $1; exit}')"
    [ -n "$OUT" ] && wlr-randr --output "$OUT" --transform "$ROT"
  ) &
fi

# Wait for the backend (max. 60 s)
for _ in $(seq 60); do
  curl -fs "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1 && break
  sleep 1
done

# cage parks the pointer in the middle of the screen where no program owns it, so the browser cannot hide it.
# Nudging it once into the browser window lets the page's "cursor: none" take effect (needs the wlrctl package).
if command -v wlrctl >/dev/null; then
  ( for delay in 4 6 10 20; do sleep "$delay"; wlrctl pointer move 1 1 >/dev/null 2>&1; done ) &
fi

exec "$BROWSER" \
  --kiosk \
  --ozone-platform=wayland \
  --noerrdialogs --disable-infobars --no-first-run \
  --disable-session-crashed-bubble --disable-translate \
  --disable-pinch --overscroll-history-navigation=0 \
  --password-store=basic \
  --check-for-update-interval=31536000 \
  --user-data-dir="$PROFILE" \
  "$URL"
