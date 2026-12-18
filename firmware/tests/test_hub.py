# Copyright (c) 2026 Cooper81 - MIT License
import copy

from fastapi.testclient import TestClient

from dennshub.config import DEFAULTS, load_config
from dennshub.main import create_app
from dennshub.store import TileStore


def cfg(**over):
    c = copy.deepcopy(DEFAULTS)
    c.update(over)
    return c


def test_broken_config_falls_back_to_defaults(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("mode: [unclosed", encoding="utf-8")
    assert load_config(p)["port"] == DEFAULTS["port"]


def test_config_merges_nested_values(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("port: 9000\nauth:\n  token: abc\n", encoding="utf-8")
    c = load_config(p)
    assert c["port"] == 9000 and c["auth"]["token"] == "abc" and c["refresh_seconds"] == 2


def test_status_thresholds_and_offline():
    s = TileStore(cfg())
    s.update("cpu", {"value": 50, "percent": 50, "text": "50 %"})
    s.update("ram", {"value": 80, "percent": 80, "text": "80 %"})
    s.update("gpu", {"value": 95, "percent": 95, "text": "95 %"})
    tiles = {t["id"]: t for t in s.snapshot()["tiles"]}
    assert tiles["cpu"]["status"] == "ok"
    assert tiles["ram"]["status"] == "warn"
    assert tiles["gpu"]["status"] == "crit"
    assert tiles["net"]["status"] == "offline"  # never received data


def test_ingest_requires_token():
    client_cfg = cfg(mode="real")
    client_cfg["auth"] = {"token": "secret"}
    with TestClient(create_app(client_cfg)) as c:
        body = {"value": 42, "percent": 42, "text": "42 %", "details": []}
        assert c.post("/api/ingest/cpu", json=body).status_code == 401
        bad = c.post("/api/ingest/cpu", json=body, headers={"Authorization": "Bearer nope"})
        assert bad.status_code == 401
        ok = c.post("/api/ingest/cpu", json=body, headers={"Authorization": "Bearer secret"})
        assert ok.status_code == 200
        assert c.post("/api/ingest/nope", json=body, headers={"Authorization": "Bearer secret"}).status_code == 404
        tiles = {t["id"]: t for t in c.get("/api/tiles").json()["tiles"]}
        assert tiles["cpu"]["online"] is True and tiles["cpu"]["text"] == "42 %"


def test_sub_line_is_passed_through():
    s = TileStore(cfg())
    s.update("claude", {"value": 5, "percent": 40, "text": "40 %", "sub": "Woche 12 % · Reset in 1 h", "details": []})
    tiles = {t["id"]: t for t in s.snapshot()["tiles"]}
    assert tiles["claude"]["sub"] == "Woche 12 % · Reset in 1 h"
    assert tiles["cpu"]["sub"] is None


def test_invisible_cursor_theme_is_valid_xcursor():
    """The kiosk hides cage's own mouse pointer with a transparent Xcursor theme (checked structurally here)."""
    import struct
    from pathlib import Path
    theme = Path(__file__).resolve().parents[2] / "scripts" / "cursors" / "dennshub-blank"
    assert (theme / "index.theme").is_file()
    for name in ("left_ptr", "default", "text", "pointer"):
        data = (theme / "cursors" / name).read_bytes()
        assert data[:4] == b"Xcur"
        header, version, ntoc = struct.unpack_from("<III", data, 4)
        assert (header, ntoc) == (16, 1)
        ctype, nominal, pos = struct.unpack_from("<III", data, 16)
        assert ctype == 0xFFFD0002
        chdr, ctype2, _, _, w, h = struct.unpack_from("<IIIIII", data, pos)
        assert (chdr, ctype2) == (36, 0xFFFD0002) and (w, h) == (24, 24)
        pixels = data[pos + 36:]
        assert len(pixels) == w * h * 4 and not any(pixels)  # every pixel fully transparent


def test_daily_update_runs_at_ten_so_it_cannot_wake_a_display_switched_off_at_night():
    from pathlib import Path
    timer = (Path(__file__).resolve().parents[2] / "packaging" / "systemd" / "dennshub-update.timer").read_text()
    assert "OnCalendar=*-*-* 10:00:00" in timer and "RandomizedDelaySec=10min" in timer


def test_kiosk_service_uses_the_blank_cursor_theme():
    from pathlib import Path
    unit = (Path(__file__).resolve().parents[2] / "packaging" / "systemd" / "dennshub-kiosk.service").read_text()
    assert "XCURSOR_THEME=dennshub-blank" in unit and "/opt/dennshub/scripts/cursors" in unit


def test_default_pages_have_pc_and_proxmox():
    ids = [p["id"] for p in DEFAULTS["pages"]]
    assert ids == ["pc", "proxmox", "apps"]
    assert DEFAULTS["pages"][0]["requires"] == "pc" and "requires" not in DEFAULTS["pages"][1]
    all_ids = [t["id"] for t in DEFAULTS["tiles"]]
    assert len(all_ids) == len(set(all_ids)) == 17  # 8 PC + 8 Proxmox + 1 app


def test_old_flat_tiles_config_becomes_one_page(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("tiles:\n  - {id: a, title: A}\n  - {id: b, title: B}\n", encoding="utf-8")
    c = load_config(p)
    assert [pg["id"] for pg in c["pages"]] == ["pc"]
    assert [t["id"] for t in c["tiles"]] == ["a", "b"]


def test_duplicate_tile_ids_fall_back_to_default_pages(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("pages:\n  - {id: x, title: X, tiles: [{id: a}, {id: a}]}\n", encoding="utf-8")
    assert [pg["id"] for pg in load_config(p)["pages"]] == ["pc", "proxmox", "apps"]


def test_tile_order_is_saved_and_restored(tmp_path):
    c = cfg(data_dir=str(tmp_path))
    s = TileStore(c)
    new = list(reversed(s.pages[0]["tiles"]))
    s.set_layout("pc", new)
    assert TileStore(c).pages[0]["tiles"] == new  # survives a restart
    with __import__("pytest").raises(ValueError):
        s.set_layout("pc", new[:-1])  # must contain exactly the tiles of the page
    with __import__("pytest").raises(KeyError):
        s.set_layout("nope", new)


def test_layout_api_needs_token_from_network_but_not_from_loopback(tmp_path):
    c = cfg(mode="real", data_dir=str(tmp_path))
    c["auth"] = {"token": "secret"}
    order = [t["id"] for t in c["pages"][1]["tiles"]][::-1]
    body = {"page": "proxmox", "order": order}
    with TestClient(create_app(c)) as net:  # TestClient is not loopback
        assert net.post("/api/layout", json=body).status_code == 403
        ok = net.post("/api/layout", json=body, headers={"Authorization": "Bearer secret"})
        assert ok.status_code == 200
        pages = {p["id"]: p for p in net.get("/api/tiles").json()["pages"]}
        assert pages["proxmox"]["tiles"] == order
    with TestClient(create_app(c), client=("127.0.0.1", 50000)) as local:
        assert local.post("/api/layout", json={"page": "proxmox", "order": order}).status_code == 200


def test_companion_online_only_counts_pc_tiles():
    s = TileStore(cfg())
    assert s.snapshot()["companion_online"] is False
    s.update("pi", {"value": 40, "percent": 40, "text": "40 °C"})  # Pi itself does not count
    s.update("pve_cpu", {"value": 5, "percent": 5, "text": "5 %"})  # neither does Proxmox
    assert s.snapshot()["companion_online"] is False
    s.update("cpu", {"value": 5, "percent": 5, "text": "5 %"})
    assert s.snapshot()["companion_online"] is True


def test_level_override_and_custom_ttl():
    s = TileStore(cfg())
    s.update("pve_backup", {"value": 0, "percent": None, "text": "Fehler", "level": "crit", "ttl": 120})
    t = {x["id"]: x for x in s.snapshot()["tiles"]}["pve_backup"]
    assert t["status"] == "crit" and t["online"] is True
    s.data["pve_backup"]["updated"] -= 60  # a normal tile (15 s) would be offline, this one has ttl 120
    assert {x["id"]: x for x in s.snapshot()["tiles"]}["pve_backup"]["online"] is True


def test_ingest_disabled_without_token():
    with TestClient(create_app(cfg(mode="real"))) as c:
        assert c.post("/api/ingest/cpu", json={"value": 1}).status_code == 503


def test_ui_files_are_revalidated_so_the_display_shows_updates():
    from fastapi.testclient import TestClient
    from dennshub.config import DEFAULTS
    from dennshub.main import create_app
    with TestClient(create_app(DEFAULTS)) as c:
        for path in ("/", "/app.js", "/style.css"):
            assert c.get(path).headers["cache-control"] == "no-cache"
        assert "cache-control" not in c.get("/api/health").headers
