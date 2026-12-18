# Copyright (c) 2026 Cooper81 - MIT License
"""Apps page: config, AppManager (with a fake process, never a real one) and the API."""
import copy
import sys

import pytest
from fastapi.testclient import TestClient

from dennshub.apps import AppError, AppManager
from dennshub.config import DEFAULTS, build_apps_page, load_config
from dennshub.main import create_app

REAL_EXE = sys.executable  # an existing absolute path, so the app counts as "installed"


class FakeProc:
    pid = 424242  # never used for real signals: tests replace AppManager._signal

    def __init__(self, code=None):
        self.code = code
        self.terminated = False

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        self.code = 0 if self.code is None else self.code
        return self.code


class Popen:
    """Records how an app was started and hands out a FakeProc."""

    def __init__(self):
        self.calls, self.proc = [], FakeProc()

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        return self.proc


def cfg(apps=None, **over):
    c = copy.deepcopy(DEFAULTS)
    c.update(over)
    if apps is not None:
        c["apps"] = apps
    return c


def one_app(exe=REAL_EXE, **extra):
    return [{"id": "iptv", "title": "Denn's IPTV", "command": [exe], **extra}]


@pytest.fixture
def signals(monkeypatch):
    sent = []
    monkeypatch.setattr(AppManager, "_signal", staticmethod(lambda proc, sig: sent.append(sig)))
    return sent


# ---------- config ----------

def test_default_config_has_an_apps_page_with_iptv():
    pages = {p["id"]: p for p in DEFAULTS["pages"]}
    assert list(pages) == ["pc", "proxmox", "apps"]
    tile = pages["apps"]["tiles"][0]
    assert tile["id"] == "app_iptv" and tile["action"] == "launch" and tile["app"] == "iptv"
    assert "requires" not in pages["apps"]  # the Apps page stays usable when the PC is off


def test_custom_apps_rebuild_the_page_and_invalid_ones_are_skipped(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("apps:\n  - {id: kodi, title: Kodi, command: [/usr/bin/kodi]}\n  - {id: 'Bad Id!', command: [x]}\n  - {id: nocmd}\n", encoding="utf-8")
    c = load_config(p)
    apps_page = next(pg for pg in c["pages"] if pg["id"] == "apps")
    assert [t["id"] for t in apps_page["tiles"]] == ["app_kodi"]
    assert "app_kodi" in [t["id"] for t in c["tiles"]]


def test_empty_apps_list_removes_the_page_and_custom_pages_are_untouched(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("apps: []\n", encoding="utf-8")
    assert [pg["id"] for pg in load_config(p)["pages"]] == ["pc", "proxmox"]
    q = tmp_path / "d.yaml"
    q.write_text("pages:\n  - {id: mine, title: Mine, tiles: [{id: x}]}\n", encoding="utf-8")
    assert [pg["id"] for pg in load_config(q)["pages"]] == ["mine"]
    assert build_apps_page("nonsense") is None


# ---------- AppManager ----------

def test_tile_states_ready_missing_running_crashed(signals):
    popen = Popen()
    m = AppManager(cfg(one_app()), popen=popen)
    assert m.payload("iptv")["text"] == "Starten"
    missing = AppManager(cfg(one_app("/nonexistent/app")), popen=popen)
    assert missing.payload("iptv")["text"] == "Nicht installiert" and missing.payload("iptv")["level"] == "warn"
    m.launch("iptv")
    assert m.payload("iptv")["text"] == "Läuft"
    popen.proc.code = 139  # the app dies with an error
    crashed = m.payload("iptv")
    assert crashed["text"] == "Abgestürzt" and crashed["level"] == "crit" and "139" in crashed["sub"]


def test_requires_checks_the_real_files_behind_a_wrapper_command():
    wrapped = one_app("dbus-run-session", requires=[REAL_EXE, "/nonexistent/helper"])
    m = AppManager(cfg(wrapped), popen=Popen())
    p = m.payload("iptv")
    assert p["text"] == "Nicht installiert" and p["sub"] == "Fehlt: helper"  # names exactly what is missing
    with pytest.raises(AppError, match="fehlt: /nonexistent/helper"):
        m.launch("iptv")
    ok = AppManager(cfg(one_app("whatever-wrapper", requires=REAL_EXE)), popen=Popen())
    assert ok.payload("iptv")["text"] == "Starten"  # only "requires" counts, not the wrapper in "command"


def test_default_iptv_app_runs_inside_its_own_keyring_session():
    iptv = DEFAULTS["apps"][0]
    assert iptv["command"][:2] == ["dbus-run-session", "--"]
    script = iptv["command"][-1]
    assert "gnome-keyring-daemon --unlock" in script and script.rstrip().endswith("exit 127") and "$HOME/apps/iptv" in script and "/opt/denns-iptv" in script
    assert "/opt/denns-iptv/denns_iptv" in iptv["requires_any"][1] and "gnome-keyring-daemon" in iptv["requires"]
    assert iptv["install"]["github"] == "Cooper81/Denn-s-IPTV"


def test_launch_uses_the_kiosk_session_and_the_app_folder(tmp_path):
    popen = Popen()
    m = AppManager(cfg(one_app(env={"FOO": 1}), data_dir=str(tmp_path)), popen=popen)
    m.launch("iptv")
    cmd, kw = popen.calls[0]
    assert cmd == [REAL_EXE]
    assert kw["env"]["WAYLAND_DISPLAY"] and kw["env"]["XDG_RUNTIME_DIR"] and kw["env"]["GDK_BACKEND"] == "wayland"
    assert kw["env"]["FOO"] == "1" and kw["cwd"]


def test_launch_errors():
    popen = Popen()
    m = AppManager(cfg(one_app()), popen=popen)
    with pytest.raises(AppError) as e:
        m.launch("nope")
    assert e.value.code == 404
    missing = AppManager(cfg(one_app("/nonexistent/app")), popen=popen)
    with pytest.raises(AppError, match="nicht installiert"):
        missing.launch("iptv")
    m.launch("iptv")
    with pytest.raises(AppError, match="läuft bereits"):
        m.launch("iptv")


def test_only_one_app_at_a_time(signals):
    apps = one_app() + [{"id": "other", "title": "Other", "command": [REAL_EXE]}]
    m = AppManager(cfg(apps), popen=Popen())
    m.launch("iptv")
    with pytest.raises(AppError, match="erst beenden"):
        m.launch("other")


def test_stop_ends_the_app_and_is_not_reported_as_a_crash(signals):
    popen = Popen()
    m = AppManager(cfg(one_app()), popen=popen)
    m.launch("iptv")
    assert m.stop() == ["iptv"] and signals  # a termination signal was sent
    assert m.payload("iptv")["text"] == "Starten"
    assert m.stop() == []  # nothing left to stop


def test_start_failure_is_a_readable_error():
    def boom(cmd, **kw):
        raise OSError(2, "No such file or directory")
    with pytest.raises(AppError, match="Start fehlgeschlagen"):
        AppManager(cfg(one_app()), popen=boom).launch("iptv")


# ---------- API ----------

def hub(tmp_path, popen):
    c = cfg(one_app(), mode="real", data_dir=str(tmp_path))
    c["auth"] = {"token": "secret"}
    c["pages"] = [p for p in c["pages"]]
    from dennshub.config import build_apps_page
    c["pages"] = [p for p in c["pages"] if p["id"] != "apps"] + [build_apps_page(c["apps"])]
    c["tiles"] = [t for p in c["pages"] for t in p["tiles"]]
    return create_app(c, app_popen=popen)


def test_api_launch_needs_token_from_the_network_and_works_on_the_display(tmp_path, signals):
    popen = Popen()
    with TestClient(hub(tmp_path, popen)) as net:
        assert net.post("/api/apps/iptv/launch").status_code == 403
        assert net.post("/api/apps/stop").status_code == 403
        auth = {"Authorization": "Bearer secret"}
        assert net.post("/api/apps/nope/launch", headers=auth).status_code == 404
        assert net.post("/api/apps/iptv/launch", headers=auth).status_code == 202
        assert net.post("/api/apps/iptv/launch", headers=auth).status_code == 409  # already running
        tiles = {t["id"]: t for t in net.get("/api/tiles").json()["tiles"]}
        assert tiles["app_iptv"]["text"] == "Läuft" and tiles["app_iptv"]["action"] == "launch"
        assert net.get("/api/apps").json() == [{"id": "iptv", "title": "Denn's IPTV", "running": True, "installed": False}]
        assert net.post("/api/apps/stop", headers=auth).json() == {"stopped": ["iptv"]}
    popen2 = Popen()
    with TestClient(hub(tmp_path, popen2), client=("127.0.0.1", 5000)) as local:
        assert local.post("/api/apps/iptv/launch").status_code == 202  # the display itself needs no token
        assert len(popen2.calls) == 1


def test_launch_gives_apps_the_blank_cursor_theme():
    popen = Popen()
    m = AppManager(cfg(one_app()), popen=popen)
    m.launch("iptv")
    env = popen.calls[-1][1]["env"]
    assert env["XCURSOR_THEME"] == "dennshub-blank"
    assert "scripts" in env["XCURSOR_PATH"]


def test_pointer_is_pushed_into_the_corner_while_the_app_runs():
    from dennshub.apps import park_pointer
    calls, alive = [], iter([True, True, False])
    park_pointer({"WAYLAND_DISPLAY": "wayland-0"}, lambda: next(alive), delays=(1, 2, 3, 4),
                 run=lambda cmd, **kw: calls.append((cmd, kw["env"])), sleep=lambda s: None)
    assert len(calls) == 2  # stops as soon as the app is gone
    assert calls[0][0] == ["wlrctl", "pointer", "move", "10000", "10000"]
    assert calls[0][1]["WAYLAND_DISPLAY"] == "wayland-0"


def test_pointer_parking_gives_up_quietly_without_wlrctl():
    from dennshub.apps import park_pointer
    def missing(*a, **kw):
        raise FileNotFoundError("wlrctl")
    park_pointer({}, lambda: True, delays=(1, 2), run=missing, sleep=lambda s: None)
