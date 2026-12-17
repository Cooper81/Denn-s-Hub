#!/usr/bin/env bash
# Sends sound to the monitor's HDMI speakers: finds the HDMI port with a display attached and
# makes the matching sound card the ALSA default. Never overwrites an existing /etc/asound.conf.
set -u
CONF=/etc/asound.conf
[[ -e "$CONF" ]] && { echo "audio: $CONF existiert bereits, unveraendert"; exit 0; }
[[ -r /proc/asound/cards ]] || exit 0
for st in /sys/class/drm/card*-HDMI-A-*/status; do
  [[ -r "$st" ]] || continue
  [[ "$(cat "$st")" == "connected" ]] || continue
  port="${st##*-HDMI-A-}"; port="${port%/status}"          # 1 or 2
  name="vc4-hdmi-$((port - 1))"                            # HDMI-A-1 -> vc4-hdmi-0
  card="$(awk -v n="$name" '$0 ~ "\\[" n " *\\]" {print $1; exit}' /proc/asound/cards)"
  [[ -n "$card" ]] || continue
  printf 'defaults.pcm.card %s\ndefaults.ctl.card %s\n' "$card" "$card" > "$CONF"
  echo "audio: $name (Karte $card) ist jetzt Standard"
  exit 0
done
echo "audio: kein HDMI-Monitor erkannt, nichts geaendert"
exit 0
