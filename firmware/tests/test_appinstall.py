# Copyright (c) 2026 Cooper81 - MIT License
"""Install apps from a URL: web apps, programs (download, checksum, arm64 check, safe extract), removal, safety."""
import copy
import hashlib
import io
import tarfile
import time
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

import dennshub.appinstall as inst
from dennshub.config import DEFAULTS
from dennshub.main import create_app

TOKEN = "t0ken"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def elf(machine=183, appimage=False):
    head = bytearray(b"\x7fELF" + bytes([2, 1, 1, 0]))
    head += (b"AI\x02" + b"\x00" * 5) if appimage else b"\x00" * 8
    head += b"\x02\x00" + machine.to_bytes(2, "little") + b"\x00" * 40
    return bytes(head)


def tar_bytes(files: dict, links: dict | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, (data, mode) in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            tf.addfile(info, io.BytesIO(data))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type, info.linkname = tarfile.SYMTYPE, target
            tf.addfile(info)
    return buf.getvalue()


def zip_bytes(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def make_client(tmp_path, served: dict):
    """Hub whose downloads come from `served` {url: bytes} instead of the internet."""
    def handler(request: httpx.Request):
        body = served.get(str(request.url))
        return httpx.Response(200, content=body) if body is not None else httpx.Response(404)

    cfg = copy.deepcopy(DEFAULTS)
    cfg.update(data_dir=str(tmp_path), auth={"token": TOKEN})
    factory = lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return TestClient(create_app(cfg, install_client=factory), client=("10.0.0.5", 5000))


def wait_done(c, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        st = c.get("/api/apps/install/status").json()
        if st["state"] in ("done", "error"):
            return st
        time.sleep(0.05)
    raise AssertionError("install did not finish")


def tile_ids(c):
    return [t["id"] for t in c.get("/api/tiles").json()["tiles"]]


# ---------- web apps ----------

def test_web_app_becomes_a_tile_and_survives_restart(tmp_path):
    with make_client(tmp_path, {}) as c:
        r = c.post("/api/apps/install", headers=AUTH, json={"kind": "web", "title": "Home Assistant", "url": "http://192.168.2.50:8123"})
        assert r.status_code == 201 and r.json()["id"] == "home-assistant"
        assert "app_home-assistant" in tile_ids(c)
        app = next(a for a in c.get("/api/apps").json() if a["id"] == "home-assistant")
        assert app["installed"] is True
    with make_client(tmp_path, {}) as c2:
        assert "app_home-assistant" in tile_ids(c2)
        assert c2.delete("/api/apps/home-assistant", headers=AUTH).status_code == 200
        assert "app_home-assistant" not in tile_ids(c2)
    with make_client(tmp_path, {}) as c3:
        assert "app_home-assistant" not in tile_ids(c3)


def test_web_app_command_is_built_by_the_hub_from_the_url_only(tmp_path):
    rec = {"id": "wetter", "title": "Wetter", "kind": "web", "url": "https://wetter.example/de"}
    app = inst.build_app(rec, tmp_path)
    assert "--app=https://wetter.example/de" in app["command"] and "--kiosk" not in app["command"]
    assert f"--user-data-dir={tmp_path / 'webapps' / 'wetter'}" in app["command"]
    # a record cannot smuggle in its own command
    rec2 = {**rec, "command": ["rm", "-rf", "/"], "url": "javascript:alert(1)"}
    assert inst.build_app(rec2, tmp_path) is None


@pytest.mark.parametrize("url", ["", "ftp://x.y/f", "javascript:alert(1)", "file:///etc/passwd", "https://u:p@x.y", "https://x.y/a b",
                                 "--no-sandbox", "https://" + "a" * 600])
def test_bad_urls_are_rejected(tmp_path, url):
    with make_client(tmp_path, {}) as c:
        for kind in ("web", "binary"):
            assert c.post("/api/apps/install", headers=AUTH, json={"kind": kind, "title": "x", "url": url}).status_code == 422


def test_install_needs_the_token(tmp_path):
    with make_client(tmp_path, {}) as c:
        assert c.post("/api/apps/install", json={"kind": "web", "title": "x", "url": "https://a.b"}).status_code == 401
        assert c.delete("/api/apps/iptv").status_code == 401


def test_apps_from_config_cannot_be_removed(tmp_path):
    with make_client(tmp_path, {}) as c:
        assert c.delete("/api/apps/iptv", headers=AUTH).status_code == 409
        assert c.delete("/api/config/tiles/app_iptv", headers=AUTH).status_code == 409


# ---------- programs ----------

def test_single_arm64_program_installs_and_is_removed_with_its_files(tmp_path):
    data = elf()
    url = "https://example.org/tool-arm64"
    with make_client(tmp_path, {url: data}) as c:
        r = c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "Tool", "url": url,
                                                           "sha256": hashlib.sha256(data).hexdigest()})
        assert r.status_code == 202
        assert wait_done(c)["state"] == "done"
        assert (tmp_path / "apps" / "tool" / "app").is_file()
        assert "app_tool" in tile_ids(c)
        assert not (tmp_path / "tmp" / "download.bin").exists()
        assert c.delete("/api/apps/tool", headers=AUTH).status_code == 200
        assert not (tmp_path / "apps" / "tool").exists()


def test_wrong_checksum_installs_nothing(tmp_path):
    url = "https://example.org/x"
    with make_client(tmp_path, {url: elf()}) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "X", "url": url, "sha256": "0" * 64})
        st = wait_done(c)
        assert st["state"] == "error" and "Pruefsumme" in st["message"]
        assert not (tmp_path / "apps" / "x").exists() and "app_x" not in tile_ids(c)


def test_program_for_the_wrong_architecture_is_refused(tmp_path):
    url = "https://example.org/x86"
    with make_client(tmp_path, {url: elf(machine=62)}) as c:  # x86-64
        c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "X86", "url": url})
        st = wait_done(c)
        assert st["state"] == "error" and "arm64" in st["message"]


def test_appimage_gets_the_extract_and_run_switch(tmp_path):
    url = "https://example.org/a.AppImage"
    with make_client(tmp_path, {url: elf(appimage=True)}) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "Img", "url": url})
        assert wait_done(c)["state"] == "done"
    from dennshub.apps import AppManager
    cfg = copy.deepcopy(DEFAULTS); cfg["data_dir"] = str(tmp_path)
    assert AppManager(cfg).apps["img"]["env"] == {"APPIMAGE_EXTRACT_AND_RUN": "1"}


def test_archive_with_one_top_folder_and_autodetected_start_file(tmp_path):
    url = "https://example.org/player.tar.gz"
    arc = tar_bytes({"player/player": (elf(), 0o755), "player/lib/libx.so": (elf(), 0o755), "player/readme.txt": (b"hi", 0o644)})
    with make_client(tmp_path, {url: arc}) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "Player", "url": url})
        assert wait_done(c)["state"] == "done"
        assert (tmp_path / "apps" / "player" / "player").is_file()
        rec = next(r for r in inst.load_records(tmp_path) if r["id"] == "player")
        assert rec["entry"] == "player"


def test_archive_with_several_programs_asks_for_the_start_file(tmp_path):
    url = "https://example.org/two.zip"
    arc = tar_bytes({"a/one": (elf(), 0o755), "a/two": (elf(), 0o755)})
    with make_client(tmp_path, {url: arc}) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "Spiel", "url": url})
        st = wait_done(c)
        assert st["state"] == "error" and "Startdatei" in st["message"]
        c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "Spiel", "url": url, "entry": "two"})
        assert wait_done(c)["state"] == "done"


@pytest.mark.parametrize("make", [
    lambda: tar_bytes({"../evil": (b"x", 0o644)}),
    lambda: tar_bytes({"/etc/evil": (b"x", 0o644)}),
    lambda: tar_bytes({"ok/file": (b"x", 0o644)}, links={"ok/link": "../../../etc/passwd"}),
    lambda: zip_bytes({"../evil": b"x"}),
])
def test_unsafe_archives_are_refused(tmp_path, make):
    url = "https://example.org/bad"
    with make_client(tmp_path, {url: make()}) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "Bad", "url": url})
        assert wait_done(c)["state"] == "error"
        assert not (tmp_path / "evil").exists() and not (tmp_path.parent / "evil").exists()
        assert not (tmp_path / "apps" / "bad").exists()


def test_start_file_hint_cannot_leave_the_program_folder(tmp_path):
    url = "https://example.org/p.tar.gz"
    arc = tar_bytes({"p/run": (elf(), 0o755)})
    with make_client(tmp_path, {url: arc}) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "P", "url": url, "entry": "../../etc/passwd"})
        assert wait_done(c)["state"] == "error"


def test_download_errors_and_size_limit(tmp_path, monkeypatch):
    with make_client(tmp_path, {}) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "Gone", "url": "https://example.org/404"})
        assert "404" in wait_done(c)["message"]
    monkeypatch.setattr(inst, "MAX_DOWNLOAD", 100)
    url = "https://example.org/big"
    with make_client(tmp_path, {url: elf() + b"\x00" * 500}) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "binary", "title": "Big", "url": url})
        assert "zu gross" in wait_done(c)["message"]


def test_only_one_install_at_a_time(tmp_path):
    installer = inst.Installer(tmp_path)
    installer.begin("x")
    with pytest.raises(inst.InstallError):
        installer.begin("y")


def test_broken_registry_file_is_ignored(tmp_path):
    (tmp_path / "apps.json").write_text("{kaputt")
    assert inst.load_records(tmp_path) == []
    (tmp_path / "apps.json").write_text('[{"id": "../x", "kind": "web", "url": "https://a.b"}, {"id": "ok", "kind": "web", "url": "https://a.b"}]')
    assert [r["id"] for r in inst.load_records(tmp_path)] == ["ok"]


def test_installed_app_cannot_take_the_id_of_a_config_app(tmp_path):
    with make_client(tmp_path, {}) as c:
        r = c.post("/api/apps/install", headers=AUTH, json={"kind": "web", "title": "Denn's IPTV", "url": "https://a.b"})
        assert r.status_code == 201 and r.json()["id"] != "iptv"


# ---------- apps with a GitHub release source (Denn's IPTV) ----------

IPTV_TAR = tar_bytes({"denns-iptv/denns_iptv": (elf(), 0o755), "denns-iptv/lib/libapp.so": (elf(), 0o755), "denns-iptv/data/x.dat": (b"d", 0o644)})
IPTV_API = "https://api.github.com/repos/Cooper81/Denn-s-IPTV/releases/latest"
IPTV_URL = "https://github.com/Cooper81/Denn-s-IPTV/releases/download/v1.5.0/denns-iptv-1.5.0-linux-arm64.tar.gz"
SUMS_URL = "https://github.com/Cooper81/Denn-s-IPTV/releases/download/v1.5.0/SHA256SUMS.txt"


def release_json(with_sums=True, with_asset=True):
    assets = []
    if with_asset:
        assets.append({"name": "denns-iptv-1.5.0-linux-arm64.tar.gz", "browser_download_url": IPTV_URL})
        assets.append({"name": "denns-iptv-1.5.0-linux-x86_64.AppImage", "browser_download_url": "https://x.y/z"})
    if with_sums:
        assets.append({"name": "SHA256SUMS.txt", "browser_download_url": SUMS_URL})
    return {"tag_name": "v1.5.0", "assets": assets}


def iptv_served(sha=None, **kw):
    import json
    sha = sha or hashlib.sha256(IPTV_TAR).hexdigest()
    return {IPTV_API: json.dumps(release_json(**kw)).encode(), IPTV_URL: IPTV_TAR,
            SUMS_URL: f"{sha}  denns-iptv-1.5.0-linux-arm64.tar.gz\n{'0' * 64}  other.apk\n".encode()}


def test_parse_sums_accepts_sha256sum_formats():
    h = "a" * 64
    assert inst.parse_sums(f"{h}  file.tar.gz\n{h.upper()} *star.bin\nnonsense\n") == {"file.tar.gz": h, "star.bin": h}


def test_iptv_installs_from_the_newest_release_with_checksum(tmp_path):
    with make_client(tmp_path, iptv_served()) as c:
        assert c.post("/api/apps/iptv/install", headers=AUTH).status_code == 202
        st = wait_done(c)
        assert st["state"] == "done" and "v1.5.0" in st["message"]
        assert (tmp_path / "apps" / "iptv" / "denns_iptv").is_file()
        assert (tmp_path / "apps" / "iptv" / "lib" / "libapp.so").is_file()
        tile = next(t for t in c.get("/api/tiles").json()["tiles"] if t["id"] == "app_iptv")
        assert tile["text"] in ("Starten", "Nicht installiert")  # keyring tools may be missing on the build machine
        assert tile["sub"] != "Fehlt: denns_iptv"


def test_iptv_install_refuses_a_wrong_or_missing_checksum(tmp_path):
    with make_client(tmp_path, iptv_served(sha="1" * 64)) as c:
        c.post("/api/apps/iptv/install", headers=AUTH)
        assert "Pruefsumme" in wait_done(c)["message"]
        assert not (tmp_path / "apps" / "iptv").exists()
    with make_client(tmp_path, iptv_served(with_sums=False)) as c:
        c.post("/api/apps/iptv/install", headers=AUTH)
        st = wait_done(c)
        assert st["state"] == "error" and "SHA256SUMS" in st["message"]


def test_iptv_install_reports_a_release_without_the_arm64_file(tmp_path):
    with make_client(tmp_path, iptv_served(with_asset=False)) as c:
        c.post("/api/apps/iptv/install", headers=AUTH)
        assert "linux-arm64.tar.gz" in wait_done(c)["message"]


def test_release_install_needs_token_and_only_works_for_apps_with_a_source(tmp_path):
    with make_client(tmp_path, iptv_served()) as c:
        assert c.post("/api/apps/iptv/install").status_code == 401
        assert c.post("/api/apps/nope/install", headers=AUTH).status_code == 404
        c.post("/api/apps/install", headers=AUTH, json={"kind": "web", "title": "Web", "url": "https://a.b"})
        assert c.post("/api/apps/web/install", headers=AUTH).status_code == 404  # no "install" source


def test_update_replaces_the_old_version(tmp_path):
    with make_client(tmp_path, iptv_served()) as c:
        c.post("/api/apps/iptv/install", headers=AUTH); wait_done(c)
        (tmp_path / "apps" / "iptv" / "stale.txt").write_text("old")
        c.post("/api/apps/iptv/install", headers=AUTH)
        assert wait_done(c)["state"] == "done"
        assert not (tmp_path / "apps" / "iptv" / "stale.txt").exists()
        assert not (tmp_path / "apps" / "iptv.old").exists()


def test_missing_program_is_found_in_either_place(tmp_path):
    from dennshub.apps import AppManager
    cfg = copy.deepcopy(DEFAULTS); cfg["data_dir"] = str(tmp_path / "d")
    m = AppManager(cfg)
    assert m._missing({**m.apps["iptv"], "requires": []}) is not None
    (tmp_path / "d" / "apps" / "iptv").mkdir(parents=True)
    (tmp_path / "d" / "apps" / "iptv" / "denns_iptv").write_bytes(elf())
    assert m._missing({**m.apps["iptv"], "requires": []}) is None


# ---------- update from inside the app: install the newest release, then start it again ----------

class _Proc:
    pid = 424242

    def __init__(self):
        self.code = None

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        return self.code


class _Popen:
    def __init__(self):
        self.calls, self.procs = [], []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        self.procs.append(_Proc())
        return self.procs[-1]


def update_client(monkeypatch, tmp_path, served, popen, host="127.0.0.1"):
    import sys
    from dennshub.apps import AppManager
    from dennshub.config import build_apps_page

    def handler(request: httpx.Request):
        body = served.get(str(request.url))
        return httpx.Response(200, content=body) if body is not None else httpx.Response(404)

    cfg = copy.deepcopy(DEFAULTS)
    cfg.update(data_dir=str(tmp_path), auth={"token": TOKEN})
    cfg["apps"] = [{"id": "iptv", "title": "IPTV", "command": [sys.executable],
                    "install": {"github": "Cooper81/Denn-s-IPTV", "asset": "linux-arm64.tar.gz", "entry": "denns_iptv"}}]
    cfg["pages"] = [p for p in cfg["pages"] if p["id"] != "apps"] + [build_apps_page(cfg["apps"])]
    monkeypatch.setattr(AppManager, "_signal", staticmethod(lambda proc, sig: setattr(proc, "code", -15)))
    factory = lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return TestClient(create_app(cfg, app_popen=popen, install_client=factory), client=(host, 5000))


def test_running_app_is_updated_and_restarted_from_the_display(tmp_path, monkeypatch):
    popen = _Popen()
    with update_client(monkeypatch, tmp_path, iptv_served(), popen) as c:
        assert c.post("/api/apps/iptv/launch").status_code == 202
        r = c.post("/api/apps/iptv/update")
        assert r.status_code == 202 and r.json()["restart"] is True
        st = wait_done(c, seconds=15)
        assert st["state"] == "done" and "v1.5.0" in st["message"]
        deadline = time.time() + 5
        while len(popen.calls) < 2 and time.time() < deadline:
            time.sleep(0.05)
        assert len(popen.calls) == 2  # started again after the update
        assert popen.procs[0].code == -15  # the old one was closed
        assert (tmp_path / "apps" / "iptv" / "denns_iptv").is_file()


def test_failed_update_still_brings_the_app_back(tmp_path, monkeypatch):
    popen = _Popen()
    with update_client(monkeypatch, tmp_path, iptv_served(sha="1" * 64), popen) as c:
        c.post("/api/apps/iptv/launch")
        c.post("/api/apps/iptv/update")
        assert wait_done(c, seconds=15)["state"] == "error"
        deadline = time.time() + 5
        while len(popen.calls) < 2 and time.time() < deadline:
            time.sleep(0.05)
        assert len(popen.calls) == 2


def test_update_from_the_network_needs_the_token_and_pages_cannot_trigger_it(tmp_path, monkeypatch):
    with update_client(monkeypatch, tmp_path, iptv_served(), _Popen(), host="10.0.0.5") as c:
        assert c.post("/api/apps/iptv/update").status_code == 403
    with update_client(monkeypatch, tmp_path, iptv_served(), _Popen()) as c:
        assert c.post("/api/apps/iptv/update", headers={"Origin": "https://evil.example"}).status_code == 403
        assert c.post("/api/apps/nope/update").status_code == 404


# ---------- change the address of an installed web app ----------

def test_web_app_address_can_be_changed_and_survives_restart(tmp_path):
    with make_client(tmp_path, {}) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "web", "title": "Wetter", "url": "https://alt.example/a"})
        view = c.get("/api/config/tiles", headers=AUTH).json()
        tile = next(t for p in view["pages"] for t in p["tiles"] if t["id"] == "app_wetter")
        assert tile["app_kind"] == "web" and tile["url"] == "https://alt.example/a"
        r = c.put("/api/apps/wetter", headers=AUTH, json={"url": "https://neu.example/b"})
        assert r.status_code == 200 and r.json()["url"] == "https://neu.example/b"
    with make_client(tmp_path, {}) as c2:
        app = inst.build_app(next(r for r in inst.load_records(tmp_path) if r["id"] == "wetter"), tmp_path)
        assert "--app=https://neu.example/b" in app["command"]


def test_address_change_is_validated_and_limited(tmp_path):
    with make_client(tmp_path, {}) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "web", "title": "Wetter", "url": "https://alt.example/a"})
        assert c.put("/api/apps/wetter", json={"url": "https://x.y"}).status_code == 401
        for bad in ("javascript:alert(1)", "https://u:p@x.y", "kein url", ""):
            assert c.put("/api/apps/wetter", headers=AUTH, json={"url": bad}).status_code == 422
        assert c.put("/api/apps/iptv", headers=AUTH, json={"url": "https://x.y"}).status_code == 409  # app from config.yaml
        assert c.put("/api/apps/nope", headers=AUTH, json={"url": "https://x.y"}).status_code == 409


# ---------- not installed yet: the display offers to install it ----------

def test_missing_app_with_a_release_source_is_offered_for_installation(tmp_path):
    with make_client(tmp_path, iptv_served()) as c:
        time.sleep(0.2)
        tile = next(t for t in c.get("/api/tiles").json()["tiles"] if t["id"] == "app_iptv")
        assert tile["installable"] is True and tile["text"] == "Installieren"
    with update_client_installed(tmp_path, iptv_served()) as c2:
        c2.post("/api/apps/iptv/update")
        assert wait_done(c2)["state"] == "done"
        time.sleep(2.5)  # the hub refreshes the tile
        tile = next(t for t in c2.get("/api/tiles").json()["tiles"] if t["id"] == "app_iptv")
        assert tile["installable"] is False


def update_client_installed(tmp_path, served):
    """The hub as the display sees it (loopback, no token)."""
    def handler(request: httpx.Request):
        body = served.get(str(request.url))
        return httpx.Response(200, content=body) if body is not None else httpx.Response(404)

    cfg = copy.deepcopy(DEFAULTS)
    cfg.update(data_dir=str(tmp_path), auth={"token": TOKEN})
    factory = lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return TestClient(create_app(cfg, install_client=factory), client=("127.0.0.1", 5000))


def test_installable_only_when_the_program_itself_is_missing(tmp_path):
    from dennshub.apps import AppManager
    cfg = copy.deepcopy(DEFAULTS); cfg["data_dir"] = str(tmp_path)
    m = AppManager(cfg)
    assert m.installable(m.apps["iptv"]) is True
    (tmp_path / "apps" / "iptv").mkdir(parents=True)
    (tmp_path / "apps" / "iptv" / "denns_iptv").write_bytes(elf())
    assert m.installable(m.apps["iptv"]) is False  # other missing tools are not fixed by installing
