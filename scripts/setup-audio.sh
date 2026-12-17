#!/usr/bin/env bash
# Copyright (c) 2026 Cooper81 - MIT License
# Sends sound to the monitor's HDMI speakers: finds the HDMI port with a display attached and makes the matching
# sound card the ALSA default. Never overwrites an existing /etc/asound.conf. With DENNSHUB_AUDIO_WAIT=<seconds> it
# waits for the monitor to be detected (used at boot by dennshub-audio.service).
set -u
CONF="${DENNSHUB_ASOUND:-/etc/asound.conf}"
DRM="${DENNSHUB_DRM:-/sys/class/drm}"
CARDS="${DENNSHUB_CARDS:-/proc/asound/cards}"
WAIT="${DENNSHUB_AUDIO_WAIT:-0}"

[[ -e "$CONF" ]] && { echo "audio: $CONF existiert bereits, unveraendert"; exit 0; }
[[ -r "$CARDS" ]] || { echo "audio: keine Soundkarten gefunden"; exit 0; }

# card number of HDMI output N (0-based). The kernel calls it "vc4hdmi0" (id) / "vc4-hdmi-0" (name): accept both.
card_for() {
  awk -v n="$1" '/^ *[0-9]+ \[/ {cur=$1} index($0, "vc4hdmi" n) || index($0, "vc4-hdmi-" n) {print cur; exit}' "$CARDS"
}

try_once() {
  local st port card
  for st in "$DRM"/card*-HDMI-A-*/status; do
    [[ -r "$st" ]] || continue
    [[ "$(cat "$st")" == "connected" ]] || continue
    port="${st##*-HDMI-A-}"; port="${port%/status}"   # 1 or 2
    card="$(card_for $((port - 1)))"                   # HDMI-A-1 -> output 0
    [[ -n "$card" ]] || continue
    printf 'defaults.pcm.card %s\ndefaults.ctl.card %s\n' "$card" "$card" > "$CONF" || return 1
    echo "audio: HDMI-A-$port (Karte $card) ist jetzt Standard"
    return 0
  done
  return 1
}

for ((i = 0; i <= WAIT; i++)); do
  try_once && exit 0
  [[ $i -lt $WAIT ]] && sleep 1
done
echo "audio: kein HDMI-Monitor erkannt, nichts geaendert"
exit 0
