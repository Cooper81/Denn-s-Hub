# Copyright (c) 2026 Cooper81 - MIT License
"""Editor API: tile settings, hiding, custom tiles (Proxmox guest, Home Assistant value, PC value), system requests."""
import copy
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from dennshub.config import DEFAULTS
from dennshub.homeassistant import HASource, tile_payload
from dennshub.main import create_app
from dennshub.proxmox import guest_tile
from dennshub.store import TileError, TileStore

TOKEN = "t0ken"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def make_cfg(tmp_path, **over):
    cfg = copy.deepcopy(DEFAULTS)
    cfg["data_dir"] = str(tmp_path)
    cfg["auth"] = {"token": TOKEN}
    cfg.update(over)
    return cfg


def client(tmp_path):
    return TestClient(create_app(make_cfg(tmp_path)), client=("10.0.0.5", 5000))


def test_editor_requires_token_from_the_network(tmp_path):
    with client(tmp_path) as c:
        assert c.get("/api/config/tiles").status_code == 401
        assert c.get("/api/config/tiles", headers=AUTH).status_code == 200
        assert c.post("/api/system/reboot").status_code == 401


def test_editor_and_system_need_the_token_even_on_the_display_itself(tmp_path):
    # a web page opened on the Pi (loopback) must not be able to restart the Pi or change tiles
    with TestClient(create_app(make_cfg(tmp_path)), client=("127.0.0.1", 5000)) as c:
        assert c.post("/api/system/reboot").status_code == 401
        assert c.get("/api/config/tiles").status_code == 401
        assert c.post("/api/apps/install", json={"kind": "web", "title": "x", "url": "https://a.b"}).status_code == 401


def test_foreign_origin_is_refused_on_the_display_itself(tmp_path):
    with TestClient(create_app(make_cfg(tmp_path)), client=("127.0.0.1", 5000), base_url="http://127.0.0.1:8080") as c:
        assert c.post("/api/display", json={"on": True}, headers={"Origin": "https://evil.example"}).status_code == 403
        assert c.post("/api/display", json={"on": True}, headers={"Origin": "http://127.0.0.1:8080"}).status_code == 200
        assert c.post("/api/display", json={"on": True}).status_code == 200  # the kiosk page itself


def test_rename_recolor_thresholds_and_reset(tmp_path):
    with client(tmp_path) as c:
        r = c.put("/api/config/tiles/cpu", headers=AUTH, json={"title": "Prozessor", "colors": ["#112233", "#AABBCC"], "warn": 50, "crit": 80})
        assert r.status_code == 200
        tile = next(t for t in c.get("/api/tiles").json()["tiles"] if t["id"] == "cpu")
        assert tile["title"] == "Prozessor" and tile["colors"] == ["#112233", "#aabbcc"]
        view = c.get("/api/config/tiles", headers=AUTH).json()
        cpu = next(t for p in view["pages"] for t in p["tiles"] if t["id"] == "cpu")
        assert (cpu["warn"], cpu["crit"], cpu["default_title"]) == (50, 80, "CPU")
        c.put("/api/config/tiles/cpu", headers=AUTH, json={"title": None, "warn": None})  # reset
        cpu = next(t for p in c.get("/api/config/tiles", headers=AUTH).json()["pages"] for t in p["tiles"] if t["id"] == "cpu")
        assert cpu["title"] == "CPU" and cpu["warn"] == 75 and cpu["crit"] == 80


@pytest.mark.parametrize("body", [{"title": ""}, {"title": "x" * 41}, {"colors": ["red", "blue"]}, {"colors": ["#fff"]},
                                  {"warn": "viel"}, {"crit": 5000}, {"icon": "../x"}])
def test_invalid_changes_are_rejected(tmp_path, body):
    with client(tmp_path) as c:
        assert c.put("/api/config/tiles/cpu", headers=AUTH, json=body).status_code == 422


def test_unknown_tile_is_404(tmp_path):
    with client(tmp_path) as c:
        assert c.put("/api/config/tiles/nope", headers=AUTH, json={"title": "x"}).status_code == 404


def test_hidden_tiles_leave_the_dashboard_and_layout_still_works(tmp_path):
    with client(tmp_path) as c:
        c.put("/api/config/tiles/cpu", headers=AUTH, json={"hidden": True})
        snap = c.get("/api/tiles").json()
        assert "cpu" not in [t["id"] for t in snap["tiles"]]
        pc = next(p for p in snap["pages"] if p["id"] == "pc")
        assert "cpu" not in pc["tiles"]
        order = list(reversed(pc["tiles"]))
        assert c.post("/api/layout", headers=AUTH, json={"page": "pc", "order": order}).status_code == 200
        c.put("/api/config/tiles/cpu", headers=AUTH, json={"hidden": False})
        pc = next(p for p in c.get("/api/tiles").json()["pages"] if p["id"] == "pc")
        assert "cpu" in pc["tiles"] and pc["tiles"][:-1] == order


def test_custom_tiles_persist_and_can_be_removed(tmp_path):
    with client(tmp_path) as c:
        r = c.post("/api/config/tiles", headers=AUTH, json={"page": "proxmox", "kind": "pve_guest", "title": "Home Assistant VM", "vmid": 100})
        assert r.status_code == 201
        tid = r.json()["id"]
        r2 = c.post("/api/config/tiles", headers=AUTH, json={"page": "pc", "kind": "ha", "title": "Wohnzimmer", "entity": "sensor.temp", "min": 10, "max": 30})
        r3 = c.post("/api/config/tiles", headers=AUTH, json={"page": "pc", "kind": "pc_value", "title": "Laufwerk D"})
        assert r2.status_code == r3.status_code == 201 and len({tid, r2.json()["id"], r3.json()["id"]}) == 3
        assert tid in [t["id"] for t in c.get("/api/tiles").json()["tiles"]]
    # a new hub process (restart) still knows them
    with client(tmp_path) as c2:
        ids = [t["id"] for t in c2.get("/api/tiles").json()["tiles"]]
        assert tid in ids and r3.json()["id"] in ids
        assert c2.delete(f"/api/config/tiles/{tid}", headers=AUTH).status_code == 200
        assert tid not in [t["id"] for t in c2.get("/api/tiles").json()["tiles"]]
        assert c2.delete("/api/config/tiles/cpu", headers=AUTH).status_code == 409  # built-in tiles can only be hidden


@pytest.mark.parametrize("spec", [
    {"page": "pc", "kind": "ha", "title": "x", "entity": "kein entity"},
    {"page": "pc", "kind": "ha", "title": "x", "entity": "sensor.a", "min": 10, "max": 5},
    {"page": "proxmox", "kind": "pve_guest", "title": "x", "vmid": "abc"},
    {"page": "proxmox", "kind": "pve_guest", "title": "x", "vmid": 5},
    {"page": "nirgends", "kind": "pc_value", "title": "x"},
    {"page": "pc", "kind": "command", "title": "x"},
    {"page": "pc", "kind": "pc_value", "title": ""},
])
def test_invalid_custom_tiles_are_rejected(tmp_path, spec):
    with client(tmp_path) as c:
        assert c.post("/api/config/tiles", headers=AUTH, json=spec).status_code == 422


def test_pc_value_tile_is_fed_through_ingest(tmp_path):
    with client(tmp_path) as c:
        tid = c.post("/api/config/tiles", headers=AUTH, json={"page": "pc", "kind": "pc_value", "title": "D:"}).json()["id"]
        assert c.post(f"/api/ingest/{tid}", headers=AUTH, json={"value": 42, "unit": "%", "percent": 42, "text": "42 %"}).status_code == 200
        tile = next(t for t in c.get("/api/tiles").json()["tiles"] if t["id"] == tid)
        assert tile["online"] and tile["text"] == "42 %"


def test_unconfigured_sources_say_so_on_the_tile(tmp_path):
    cfg = make_cfg(tmp_path, mode="real")
    with TestClient(create_app(cfg), client=("10.0.0.5", 5000)) as c:
        tid = c.post("/api/config/tiles", headers=AUTH, json={"page": "pc", "kind": "ha", "title": "T", "entity": "sensor.t"}).json()["id"]
        import time; time.sleep(2.5)
        tile = next(t for t in c.get("/api/tiles").json()["tiles"] if t["id"] == tid)
        assert tile["status"] == "warn" and "nicht eingerichtet" in tile["sub"]


def test_system_requests_write_only_whitelisted_actions(tmp_path):
    with client(tmp_path) as c:
        assert c.post("/api/system/format-disk", headers=AUTH).status_code == 404
        assert not (tmp_path / "system.request").exists()
        for action in ("restart-hub", "reboot", "poweroff"):
            assert c.post(f"/api/system/{action}", headers=AUTH).status_code == 202
            assert (tmp_path / "system.request").read_text() == action


def test_broken_tiles_file_is_ignored(tmp_path):
    (tmp_path / "tiles.json").write_text("{kaputt")
    assert TileStore(make_cfg(tmp_path)).tile_ids  # still starts with the built-in tiles


def test_guest_tile_states():
    res = [{"type": "qemu", "vmid": 100, "name": "ha", "status": "running", "cpu": 0.1, "mem": 4e9, "maxmem": 8e9, "uptime": 3600},
           {"type": "lxc", "vmid": 101, "name": "mqtt", "status": "stopped"}]
    assert guest_tile(res, 100)["text"] == "10 %"
    assert guest_tile(res, 101)["text"] == "Aus"
    gone = guest_tile(res, 555)
    assert gone["level"] == "warn" and "555" in gone["sub"]


def test_ha_payload_and_source():
    state = {"state": "21.5", "attributes": {"unit_of_measurement": "°C", "friendly_name": "Wohnzimmer"}}
    p = tile_payload(state, {"entity": "sensor.t", "min": 10, "max": 30})
    assert p["text"] == "21.5 °C" and round(p["percent"]) == 57
    assert tile_payload({"state": "unavailable"}, {"entity": "sensor.t"})["level"] == "warn"
    assert tile_payload({"state": "an", "attributes": {}}, {"entity": "light.x"})["text"] == "an"

    seen = {}

    def handler(request: httpx.Request):
        seen["auth"] = request.headers["authorization"]
        if request.url.path.endswith("sensor.gone"):
            return httpx.Response(404)
        return httpx.Response(200, json=state)

    src = HASource({"url": "http://ha:8123", "token": "abc", "interval_seconds": 15}, transport=httpx.MockTransport(handler))
    assert src.get({"entity": "sensor.t"})["text"] == "21.5 °C" and seen["auth"] == "Bearer abc"
    assert src.get({"entity": "sensor.gone"})["sub"] == "Entity nicht gefunden"
