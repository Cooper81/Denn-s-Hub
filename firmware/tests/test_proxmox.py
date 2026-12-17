# Copyright (c) 2026 Cooper81 - MIT License
"""Proxmox source tested against a simulated Proxmox API (httpx MockTransport) - no real server needed."""
import copy
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from dennshub.config import DEFAULTS
from dennshub.main import create_app
from dennshub.proxmox import ProxmoxError, ProxmoxSource, build_tiles

NOW = 1_800_000_000.0
CONF = {"url": "https://pve.example:8006", "token_id": "DennsHUB@pam!dennshub", "token_secret": "s3cret",
        "verify_tls": False, "node": "", "interval_seconds": 10}

STATUS = {"cpu": 0.12, "cpuinfo": {"model": "Intel Xeon E-2278G", "cores": 8, "cpus": 16, "sockets": 1},
          "memory": {"used": 40e9, "total": 64e9}, "swap": {"used": 1e9, "total": 8e9},
          "loadavg": ["1.60", "1.20", "0.90"], "wait": 0.004, "uptime": 12 * 86400 + 4 * 3600 + 120,
          "pveversion": "pve-manager/8.3.2/abc", "kversion": "Linux 6.8.12-4-pve #1 SMP"}
RESOURCES = [
    {"type": "node", "node": "pve"},
    {"type": "qemu", "vmid": 100, "name": "homeassistant", "status": "running", "cpu": 0.08, "mem": 4e9, "node": "pve"},
    {"type": "lxc", "vmid": 101, "name": "nodered", "status": "running", "cpu": 0.01, "mem": 0.3e9, "node": "pve"},
    {"type": "qemu", "vmid": 106, "name": "win11-test", "status": "stopped", "node": "pve"},
    {"type": "qemu", "vmid": 900, "name": "template", "status": "stopped", "template": 1, "node": "pve"},
    {"type": "storage", "storage": "local", "node": "pve", "status": "available", "disk": 38e9, "maxdisk": 100e9},
    {"type": "storage", "storage": "nas", "node": "pve", "shared": 1, "status": "available", "disk": 81e9, "maxdisk": 100e9},
    {"type": "storage", "storage": "other-node-only", "node": "pve2", "status": "available", "disk": 1, "maxdisk": 2},
]
RRD = [{"time": 1, "netin": 2_000_000, "netout": 500_000}, {"time": 2}]  # newest sample has no data yet
TASKS_OK = [{"type": "vzdump", "status": "OK", "starttime": NOW - 7 * 3600, "endtime": NOW - 7 * 3600 + 840}]


def handler_for(status=STATUS, tasks=TASKS_OK, fail: int | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "PVEAPIToken=DennsHUB@pam!dennshub=s3cret"
        if fail:
            return httpx.Response(fail, json={"data": None})
        path = request.url.path.removeprefix("/api2/json")
        data = {"/nodes": [{"node": "pve", "status": "online"}], "/nodes/pve/status": status,
                "/cluster/resources": RESOURCES, "/nodes/pve/rrddata": RRD, "/cluster/tasks": tasks}.get(path)
        return httpx.Response(200 if data is not None else 404, json={"data": data})
    return handler


def source(**kw) -> ProxmoxSource:
    return ProxmoxSource(CONF, transport=httpx.MockTransport(handler_for(**kw)))


def test_tiles_from_api_data():
    t = build_tiles("pve", STATUS, RESOURCES, RRD, TASKS_OK, now=NOW)
    assert t["pve_cpu"]["text"] == "12 %"
    assert t["pve_ram"]["text"] == "62 %" or t["pve_ram"]["text"] == "63 %"
    assert t["pve_guests"]["text"] == "2 / 3"  # template is not counted, stopped VM is
    labels = [d["label"] for d in t["pve_guests"]["details"]]
    assert labels == ["VM 100 · homeassistant", "CT 101 · nodered", "VM 106 · win11-test"]
    assert t["pve_storage"]["text"] == "81 %"  # worst pool; storage of another node is ignored
    assert len(t["pve_storage"]["details"]) == 2
    assert t["pve_load"]["text"] == "1.60"
    assert t["pve_net"]["text"] == "↓ 2.0 MB/s"  # skips the newest sample without data
    assert t["pve_uptime"]["text"] == "12 d 4 h" and t["pve_uptime"]["sub"] == "Proxmox VE 8.3.2"
    assert t["pve_backup"]["text"] == "OK" and t["pve_backup"]["level"] == "ok"


@pytest.mark.parametrize("status,text,level", [
    ("WARNINGS: 1", "Warnung", "warn"),
    ("job errors", "Fehler", "crit"),
])
def test_backup_status_levels(status, text, level):
    tasks = [{"type": "vzdump", "status": status, "starttime": NOW - 3600, "endtime": NOW - 3000}]
    b = build_tiles("pve", STATUS, RESOURCES, RRD, tasks, now=NOW)["pve_backup"]
    assert (b["text"], b["level"]) == (text, level)


def test_running_backup_and_no_backup():
    running = [{"type": "vzdump", "starttime": NOW - 60}]
    assert build_tiles("pve", STATUS, RESOURCES, RRD, running, now=NOW)["pve_backup"]["text"] == "läuft"
    assert build_tiles("pve", STATUS, RESOURCES, RRD, [], now=NOW)["pve_backup"]["text"] == "–"
    assert "pve_backup" not in build_tiles("pve", STATUS, RESOURCES, RRD, None, now=NOW)  # tasks not readable


def test_fetch_picks_first_online_node_and_sets_ttl():
    tiles = source().fetch()
    assert set(tiles) >= {"pve_cpu", "pve_ram", "pve_guests", "pve_storage", "pve_load", "pve_net", "pve_uptime"}
    assert all(p["ttl"] == 30 for p in tiles.values())  # 3 x poll interval


@pytest.mark.parametrize("code,fragment", [(401, "Token abgelehnt"), (403, "PVEAuditor"), (500, "500")])
def test_http_errors_become_readable_messages(code, fragment):
    with pytest.raises(ProxmoxError, match=fragment):
        source(fail=code).fetch()


def test_unreachable_server():
    def boom(request):
        raise httpx.ConnectError("no route")
    with pytest.raises(ProxmoxError, match="nicht erreichbar"):
        ProxmoxSource(CONF, transport=httpx.MockTransport(boom)).fetch()


def test_secret_never_in_error_messages():
    with pytest.raises(ProxmoxError) as e:
        source(fail=401).fetch()
    assert "s3cret" not in str(e.value)


def wait_for(client, predicate, seconds=4.0):
    end = time.time() + seconds
    while time.time() < end:
        tiles = {t["id"]: t for t in client.get("/api/tiles").json()["tiles"]}
        if predicate(tiles):
            return tiles
        time.sleep(0.1)
    raise AssertionError("timeout")


def real_cfg(**proxmox):
    c = copy.deepcopy(DEFAULTS)
    c.update(mode="real")
    c["proxmox"] = {**CONF, "enabled": True, **proxmox}
    return c


def test_hub_fills_proxmox_tiles_and_reports_health():
    with TestClient(create_app(real_cfg(), pve_transport=httpx.MockTransport(handler_for()))) as c:
        tiles = wait_for(c, lambda t: t["pve_cpu"]["online"])
        assert tiles["pve_guests"]["text"] == "2 / 3"
        assert tiles["pve_backup"]["status"] == "ok"
        assert c.get("/api/health").json()["proxmox"] == {"ok": True, "error": ""}


def test_hub_shows_proxmox_problem_in_health_and_keeps_running():
    with TestClient(create_app(real_cfg(), pve_transport=httpx.MockTransport(handler_for(fail=401)))) as c:
        end = time.time() + 4
        while time.time() < end and c.get("/api/health").json()["proxmox"]["ok"] is None:
            time.sleep(0.1)
        h = c.get("/api/health").json()
        assert h["ok"] is True and h["proxmox"]["ok"] is False and "Token abgelehnt" in h["proxmox"]["error"]
        assert not {t["id"]: t for t in c.get("/api/tiles").json()["tiles"]}["pve_cpu"]["online"]


def test_enabled_without_credentials_is_reported_not_crashing():
    with TestClient(create_app(real_cfg(token_secret=""))) as c:
        h = c.get("/api/health").json()
        assert h["proxmox"]["ok"] is False and "token_secret" in h["proxmox"]["error"]
