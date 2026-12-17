# Copyright (c) 2026 Cooper81 - MIT License
"""Config loading with safe fallback to defaults (a broken config must never crash the hub)."""
from __future__ import annotations

import copy
import logging
import os
import re
from pathlib import Path

import yaml

log = logging.getLogger("dennshub.config")


def _tile(tile_id: str, title: str, icon: str, c1: str, c2: str, **extra) -> dict:
    return {"id": tile_id, "title": title, "icon": icon, "colors": [c1, c2], **extra}


# Colours follow the Denn's IPTV palette (cyan / violet / pink + extras).
PC_TILES = [
    _tile("claude", "Claude", "sparkle", "#22d3ee", "#ec4899", daily_budget=2_000_000),
    _tile("cpu", "CPU", "cpu", "#22d3ee", "#8b5cf6"),
    _tile("ram", "RAM", "ram", "#8b5cf6", "#ec4899"),
    _tile("disk", "Festplatten", "disk", "#f59e0b", "#ec4899"),
    _tile("temp", "Temperatur", "thermo", "#fb7185", "#f59e0b", warn=70, crit=85),
    _tile("gpu", "GPU", "gpu", "#10b981", "#22d3ee"),
    _tile("net", "Netzwerk", "net", "#3b82f6", "#22d3ee"),
    _tile("pi", "Hub (Pi)", "board", "#6366f1", "#8b5cf6", source="pi", warn=70, crit=80),
]

PVE_TILES = [
    _tile("pve_cpu", "Server CPU", "cpu", "#f59e0b", "#ec4899", source="proxmox"),
    _tile("pve_ram", "Server RAM", "ram", "#8b5cf6", "#22d3ee", source="proxmox"),
    _tile("pve_guests", "VMs & CTs", "guests", "#22d3ee", "#8b5cf6", source="proxmox", warn=101, crit=101),
    _tile("pve_storage", "Speicher", "storage", "#10b981", "#22d3ee", source="proxmox"),
    _tile("pve_load", "Last", "load", "#fb7185", "#f59e0b", source="proxmox"),
    _tile("pve_net", "Netzwerk", "net", "#3b82f6", "#8b5cf6", source="proxmox"),
    _tile("pve_backup", "Backup", "backup", "#45d08a", "#22d3ee", source="proxmox"),
    _tile("pve_uptime", "Laufzeit", "uptime", "#6366f1", "#ec4899", source="proxmox", warn=101, crit=101),
]


# Denn's IPTV stores logins with libsecret, which needs a Secret Service. Without a desktop there is none, so the app is
# started inside its own short-lived D-Bus session with gnome-keyring (data lives in the hub user's home, so logins persist).
# The program is looked up in $HOME/apps/iptv (installed from the editor) first, then in /opt/denns-iptv (manual install).
IPTV_START = ("command -v gnome-keyring-daemon >/dev/null && echo '' | gnome-keyring-daemon --unlock --components=secrets >/dev/null 2>&1; "
              'for d in "$HOME/apps/iptv" /opt/denns-iptv; do [ -x "$d/denns_iptv" ] && cd "$d" && exec "$d/denns_iptv"; done; '
              "echo 'Denns IPTV ist nicht installiert' >&2; exit 127")
APPS = [
    {"id": "iptv", "title": "Denn's IPTV", "icon": "tv", "colors": ["#22d3ee", "#ec4899"],
     "command": ["dbus-run-session", "--", "sh", "-c", IPTV_START],
     "requires": ["dbus-run-session", "gnome-keyring-daemon"],
     "requires_any": ["{data_dir}/apps/iptv/denns_iptv", "/opt/denns-iptv/denns_iptv"],  # at least one must exist
     # "Install" in the editor downloads the newest arm64 release from GitHub (checked with the release's SHA256SUMS)
     "install": {"github": "Cooper81/Denn-s-IPTV", "asset": "linux-arm64.tar.gz", "entry": "denns_iptv"},
     "env": {"DENNS_KIOSK": "1"},  # IPTV builds with kiosk mode: fullscreen, no title bar
     "description": "Live-TV, Filme und Serien", "hint": "Im Editor: IPTV installieren (oder Anleitung im README)"},
]


def build_apps_page(apps: list) -> dict | None:
    """The "Apps" page: one launch tile per app. Invalid entries are skipped (a typo must not break the hub)."""
    tiles = []
    for a in apps if isinstance(apps, list) else []:
        cmd = a.get("command") if isinstance(a, dict) else None
        if not (isinstance(a, dict) and re.fullmatch(r"[a-z0-9_-]+", str(a.get("id", "")))
                and isinstance(cmd, list) and cmd and all(isinstance(c, str) for c in cmd)):
            log.error("Ignoring invalid app entry: %r", a)
            continue
        tiles.append({"id": f"app_{a['id']}", "title": a.get("title", a["id"]), "icon": a.get("icon", "apps"),
                      "colors": a.get("colors", ["#22d3ee", "#8b5cf6"]), "source": "app", "action": "launch",
                      "app": a["id"], "warn": 101, "crit": 101})
    return {"id": "apps", "title": "Apps", "tiles": tiles} if tiles else None


def default_data_dir() -> str:
    """Where the hub keeps small state files (tile order). /var/lib/dennshub on the Pi, ./data elsewhere."""
    pi_dir = Path("/var/lib/dennshub")
    return str(pi_dir) if pi_dir.is_dir() and os.access(pi_dir, os.W_OK) else "./data"


DEFAULTS: dict = {
    "mode": "mock",  # mock | real
    "language": "de",
    "host": "0.0.0.0",
    "port": 8080,
    "refresh_seconds": 2,
    "offline_after_seconds": 15,
    "history_length": 120,
    "theme": "dark",
    "data_dir": default_data_dir(),
    # Target hardware: 10.1" LCD Display-H, 1024x600, USB touch (brightness via hardware knob)
    "display": {"width": 1024, "height": 600, "rotation": 0},
    "auth": {"token": ""},  # Bearer token for the Windows companion
    # Updates from GitHub Releases. channel: stable | beta. auto_install: false = only notify, install on request.
    "updates": {"enabled": True, "repo": "Cooper81/Denn-s-Hub", "channel": "stable", "auto_install": True},
    # Display off: "power" = blank the UI and switch the HDMI output off (wake via Home Assistant or the API),
    # "blank" = only a black screen (touch wakes it). The panel backlight cannot be switched by software.
    "screen": {"off_mode": "power", "output": ""},
    # Home Assistant via MQTT: the display shows up as a switch (MQTT discovery)
    "mqtt": {"enabled": False, "host": "", "port": 1883, "username": "", "password": "",
             "discovery_prefix": "homeassistant", "base_topic": "dennshub", "device_name": "Denn's Hub"},
    # Proxmox VE (real mode): read-only API token with role PVEAuditor on "/" (for the user AND the token)
    "proxmox": {"enabled": False, "url": "", "token_id": "", "token_secret": "", "verify_tls": False,
                "node": "", "interval_seconds": 10},
    # Home Assistant REST API for custom "Home Assistant value" tiles (Profile > Security > Long-lived access token)
    "homeassistant": {"enabled": False, "url": "", "token": "", "verify_tls": True, "interval_seconds": 15},
    # Programs that can be started from the "Apps" page (only from this file: the API refers to them by id)
    "apps": APPS,
    # "requires: pc" = this page needs the Windows companion; when the PC is off the hub switches to the next page.
    "pages": [
        {"id": "pc", "title": "PC", "requires": "pc", "tiles": PC_TILES},
        {"id": "proxmox", "title": "Proxmox", "tiles": PVE_TILES},
        build_apps_page(APPS),
    ],
}
DEFAULTS["pages"] = [p for p in DEFAULTS["pages"] if p]


def _flatten(cfg: dict) -> None:
    cfg["tiles"] = [t for p in cfg["pages"] for t in p["tiles"]]


_flatten(DEFAULTS)


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _pages_valid(pages) -> bool:
    if not isinstance(pages, list) or not pages:
        return False
    seen: set[str] = set()
    for p in pages:
        if not isinstance(p, dict) or not p.get("id") or not isinstance(p.get("tiles"), list) or not p["tiles"]:
            return False
        for t in p["tiles"]:
            if not isinstance(t, dict) or not t.get("id") or t["id"] in seen:
                return False
            seen.add(t["id"])
    return True


def load_config(path: str | Path | None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    if not path:
        return cfg
    p = Path(path)
    if not p.exists():
        log.warning("Config %s not found, using defaults", p)
        return cfg
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ValueError("top level must be a mapping")
        # old configs (v0.1/0.2) had a flat "tiles" list: keep it as the single PC page
        if "tiles" in data and "pages" not in data:
            data["pages"] = [{"id": "pc", "title": "PC", "requires": "pc", "tiles": data["tiles"]}]
        data.pop("tiles", None)
        merged = _merge(cfg, data)
        if "pages" not in data:  # default pages: rebuild the Apps page from the (possibly customised) apps list
            pages = [p for p in merged["pages"] if p["id"] != "apps"]
            apps_page = build_apps_page(merged.get("apps", []))
            merged["pages"] = pages + ([apps_page] if apps_page else [])
        if not _pages_valid(merged["pages"]):
            log.error("Invalid 'pages' in %s - using default pages", p)
            merged["pages"] = copy.deepcopy(DEFAULTS["pages"])
        cfg = merged
    except Exception as exc:  # fallback instead of crashing
        log.error("Invalid config %s (%s) - using defaults", p, exc)
        cfg = copy.deepcopy(DEFAULTS)
    for page in cfg["pages"]:
        for tile in page["tiles"]:
            tile.setdefault("colors", ["#22d3ee", "#8b5cf6"])
    _flatten(cfg)
    return cfg
