# Copyright (c) 2026 Cooper81 - MIT License
"""Proxmox VE source: reads the REST API with a read-only API token (role PVEAuditor) and builds the hub tiles.

The token secret is only ever sent in the Authorization header and never logged.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

import httpx

log = logging.getLogger("dennshub.proxmox")


class ProxmoxError(Exception):
    """Problem with a short, user-readable message (shown in /api/health and the log)."""


def _d(label: str, value: str) -> dict:
    return {"label": label, "value": value}


def gb(b: float, digits: int = 1) -> str:
    return f"{b / 1e9:.{digits}f} GB"


def duration(seconds: float) -> str:
    s = int(seconds)
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d} d {h} h"
    return f"{h} h {m} min" if h else f"{m} min"


def ago(ts: float, now: float) -> str:
    return "vor " + duration(max(0, now - ts)) if now - ts >= 60 else "gerade eben"


# ---------- pure functions: API data -> tile payloads (easy to test) ----------

def build_tiles(node: str, status: dict, resources: list[dict], rrd: list[dict], tasks: list[dict] | None,
                now: float | None = None) -> dict[str, dict]:
    now = now or time.time()
    out: dict[str, dict] = {}

    # CPU
    cpu = float(status.get("cpu", 0)) * 100
    info = status.get("cpuinfo", {})
    out["pve_cpu"] = dict(value=round(cpu), unit="%", percent=cpu, text=f"{cpu:.0f} %", details=[
        _d("Prozessor", str(info.get("model", "?"))),
        _d("Kerne / Threads", f"{info.get('cores', '?')} / {info.get('cpus', '?')}"),
        _d("Sockel", str(info.get("sockets", "?"))), _d("Knoten", node)])

    # RAM
    mem = status.get("memory", {})
    total, used = float(mem.get("total", 0)), float(mem.get("used", 0))
    ram = used / total * 100 if total else 0
    swap = status.get("swap", {})
    details = [_d("Belegt", gb(used)), _d("Frei", gb(total - used)), _d("Gesamt", gb(total, 0))]
    if swap.get("total"):
        details.append(_d("Swap", f"{gb(float(swap.get('used', 0)))} / {gb(float(swap['total']))}"))
    out["pve_ram"] = dict(value=round(ram), unit="%", percent=ram, text=f"{ram:.0f} %", details=details)

    # VMs & containers
    guests = sorted((r for r in resources if r.get("type") in ("qemu", "lxc") and not r.get("template")),
                    key=lambda r: int(r.get("vmid", 0)))
    running = [g for g in guests if g.get("status") == "running"]
    gd = []
    for g in guests:
        kind = "VM" if g["type"] == "qemu" else "CT"
        label = f"{kind} {g.get('vmid')} · {g.get('name', '?')}"
        if g.get("status") == "running":
            gd.append(_d(label, f"{float(g.get('cpu', 0)) * 100:.0f} % CPU · {gb(float(g.get('mem', 0)))}"))
        else:
            gd.append(_d(label, "gestoppt"))
    pct_run = len(running) / len(guests) * 100 if guests else 0
    out["pve_guests"] = dict(value=len(running), unit="", percent=pct_run, text=f"{len(running)} / {len(guests)}",
                             sub="laufen", details=gd or [_d("Keine VMs oder Container", "")])

    # Storage (one entry per storage name, shared storages appear once)
    pools: dict[str, dict] = {}
    for r in resources:
        if r.get("type") == "storage" and (r.get("node") == node or r.get("shared")):
            pools.setdefault(r["storage"], r)
    sd, worst = [], 0.0
    for name, r in sorted(pools.items()):
        size = float(r.get("maxdisk", 0))
        if r.get("status") != "available" or not size:
            sd.append(_d(name, "nicht verfügbar"))
            continue
        pct = float(r.get("disk", 0)) / size * 100
        worst = max(worst, pct)
        sd.append(_d(f"{name} ({gb(size, 0)})", f"{pct:.0f} % belegt · {gb(size - float(r.get('disk', 0)), 0)} frei"))
    out["pve_storage"] = dict(value=round(worst), unit="%", percent=worst, text=f"{worst:.0f} %",
                              sub="höchste Belegung", details=sd or [_d("Keine Speicher gefunden", "")])

    # Load
    load = [float(x) for x in status.get("loadavg", [0, 0, 0])]
    threads = int(info.get("cpus") or 1)
    wait = float(status.get("wait", 0)) * 100
    out["pve_load"] = dict(value=round(load[0], 2), unit="", percent=load[0] / threads * 100, text=f"{load[0]:.2f}",
                           sub=f"Load 1 min · {threads} Threads", details=[
                               _d("Load 1 min", f"{load[0]:.2f}"), _d("Load 5 min", f"{load[1]:.2f}"),
                               _d("Load 15 min", f"{load[2]:.2f}"), _d("IO-Wartezeit", f"{wait:.1f} %")])

    # Network (latest rrd sample that has data)
    sample = next((s for s in reversed(rrd) if s.get("netin") is not None and s.get("netout") is not None), None)
    if sample:
        down, up = float(sample["netin"]) / 1e6, float(sample["netout"]) / 1e6
        out["pve_net"] = dict(value=round(down, 1), unit="MB/s", percent=min(100, down), text=f"↓ {down:.1f} MB/s",
                              details=[_d("Empfangen", f"{down:.1f} MB/s"), _d("Gesendet", f"{up:.1f} MB/s")])

    # Backup (latest vzdump task)
    if tasks is not None:
        out["pve_backup"] = _backup_tile(tasks, now)

    # Uptime / version
    up_s = float(status.get("uptime", 0))
    ver = str(status.get("pveversion", "")).split("/")
    out["pve_uptime"] = dict(value=round(up_s / 86400, 1), unit="d", percent=None, text=duration(up_s),
                             sub=f"Proxmox VE {ver[1]}" if len(ver) > 1 else "Proxmox VE", details=[
                                 _d("Laufzeit", duration(up_s)), _d("Version", "/".join(ver[:2])),
                                 _d("Kernel", str(status.get("kversion", "?")).split(" ")[1] if " " in str(status.get("kversion", "")) else str(status.get("kversion", "?"))),
                                 _d("Knoten", node)])
    return out


def guest_tile(resources: list[dict], vmid: int, now: float | None = None) -> dict:
    """Tile payload for one VM or container (custom "pve_guest" tiles)."""
    g = next((r for r in resources if r.get("type") in ("qemu", "lxc") and int(r.get("vmid", -1)) == vmid), None)
    if g is None:
        return dict(value=0, unit="", percent=None, text="?", sub=f"ID {vmid} nicht gefunden", level="warn",
                    details=[_d("Hinweis", f"Keine VM oder Container mit der ID {vmid}")])
    kind = "VM" if g["type"] == "qemu" else "Container"
    head = [_d("Name", str(g.get("name", "?"))), _d("Art", f"{kind} {vmid}")]
    if g.get("status") != "running":
        return dict(value=0, unit="", percent=None, text="Aus", sub=str(g.get("name", "")), level="warn",
                    details=head + [_d("Status", "gestoppt")])
    cpu = float(g.get("cpu", 0)) * 100
    mem, maxmem = float(g.get("mem", 0)), float(g.get("maxmem", 0))
    details = head + [_d("Status", "laeuft"), _d("CPU", f"{cpu:.0f} %"),
                      _d("RAM", f"{gb(mem)} / {gb(maxmem)}" if maxmem else gb(mem)),
                      _d("Laufzeit", duration(float(g.get("uptime", 0))))]
    return dict(value=round(cpu), unit="%", percent=cpu, text=f"{cpu:.0f} %", sub=str(g.get("name", "")),
                level="ok", details=details)


def _backup_tile(tasks: list[dict], now: float) -> dict:
    jobs = sorted((t for t in tasks if t.get("type") == "vzdump"), key=lambda t: t.get("starttime", 0), reverse=True)
    if not jobs:
        return dict(value=0, unit="", percent=None, text="–", sub="keine Backups in den letzten Aufgaben",
                    level="ok", details=[_d("Hinweis", "Keine vzdump-Aufgaben gefunden")])
    last = jobs[0]
    status = str(last.get("status") or "")
    if not last.get("endtime"):
        text, level = "läuft", "ok"
    elif status == "OK":
        text, level = "OK", "ok"
    elif status.upper().startswith("WARNING"):
        text, level = "Warnung", "warn"
    else:
        text, level = "Fehler", "crit"
    ref = last.get("endtime") or last.get("starttime", now)
    dur = duration(last["endtime"] - last["starttime"]) if last.get("endtime") else "läuft noch"
    details = [_d("Letzter Lauf", datetime.fromtimestamp(last.get("starttime", now)).strftime("%d.%m. %H:%M")),
               _d("Status", status or "läuft"), _d("Dauer", dur)]
    for j in jobs[1:5]:
        st = str(j.get("status") or "läuft")
        details.append(_d(datetime.fromtimestamp(j.get("starttime", now)).strftime("%d.%m. %H:%M"), st))
    return dict(value=1 if level == "ok" else 0, unit="", percent=None, text=text, sub=ago(ref, now), level=level,
                details=details)


# ---------- the HTTP part ----------

class ProxmoxSource:
    def __init__(self, conf: dict, transport: httpx.BaseTransport | None = None):
        self.base = conf["url"].rstrip("/") + "/api2/json"
        self.node = conf.get("node") or ""
        self.interval = max(5, int(conf.get("interval_seconds", 10)))
        self.resources: list[dict] = []
        self.ttl = max(15, self.interval * 3)  # tiles stay "online" for a few missed polls
        self._client = httpx.Client(
            headers={"Authorization": f"PVEAPIToken={conf['token_id']}={conf['token_secret']}"},
            verify=bool(conf.get("verify_tls", False)), timeout=8.0, transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def _get(self, path: str, **params):
        try:
            r = self._client.get(self.base + path, params=params or None)
        except httpx.ConnectError:
            raise ProxmoxError("Proxmox nicht erreichbar (Adresse/Netzwerk prüfen)")
        except httpx.TimeoutException:
            raise ProxmoxError("Proxmox antwortet nicht (Zeitüberschreitung)")
        except httpx.HTTPError as exc:
            raise ProxmoxError(f"Verbindungsfehler: {type(exc).__name__}")
        if r.status_code == 401:
            raise ProxmoxError("Token abgelehnt (401): Token-ID und Secret prüfen")
        if r.status_code == 403:
            raise ProxmoxError(f"Keine Berechtigung (403) für {path}: PVEAuditor für Benutzer UND Token vergeben")
        if r.status_code >= 400:
            raise ProxmoxError(f"Proxmox meldet {r.status_code} für {path}")
        return r.json().get("data")

    def fetch(self) -> dict[str, dict]:
        """One poll: returns {tile_id: payload}. Raises ProxmoxError when Proxmox cannot be used at all."""
        node = self.node
        if not node:
            nodes = self._get("/nodes") or []
            online = [n for n in nodes if n.get("status") == "online"] or nodes
            if not online:
                raise ProxmoxError("Keine Knoten gefunden")
            node = online[0]["node"]
        status = self._get(f"/nodes/{node}/status") or {}
        resources = self._get("/cluster/resources") or []
        try:
            rrd = self._get(f"/nodes/{node}/rrddata", timeframe="hour") or []
        except ProxmoxError as exc:
            log.warning("rrddata: %s", exc)
            rrd = []
        try:
            tasks = self._get("/cluster/tasks") or []
        except ProxmoxError as exc:
            log.warning("tasks: %s", exc)
            tasks = None
        self.resources = resources  # custom guest tiles read from this
        tiles = build_tiles(node, status, resources, rrd, tasks)
        for payload in tiles.values():
            payload["ttl"] = self.ttl
        return tiles
