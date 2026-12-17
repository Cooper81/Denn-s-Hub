# Copyright (c) 2026 Cooper81 - MIT License
"""Updater tested with a fake GitHub and temp folders: versions, checksum, safe unpacking, install and rollback."""
import copy
import hashlib
import io
import json
import tarfile
import time
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dennshub import updater as u
from dennshub.config import DEFAULTS
from dennshub.main import create_app

NEW = "99.0.0"


# ---------- helpers ----------

def make_tree(root: Path, version: str, marker: str) -> Path:
    fw = root / "dennshub" / "firmware"
    (fw / "dennshub").mkdir(parents=True)
    (fw / "dennshub" / "__init__.py").write_text(f'__version__ = "{version}"\n')
    (fw / "requirements.txt").write_text("fastapi\n")
    (fw / "marker.txt").write_text(marker)
    (root / "dennshub" / "scripts").mkdir()
    (root / "dennshub" / "scripts" / "kiosk.sh").write_text("#!/bin/sh\n")
    unit = root / "dennshub" / "packaging" / "systemd"
    unit.mkdir(parents=True)
    (unit / "dennshub.service").write_text(f"[Unit]\n# {marker}\n")
    return root / "dennshub"


def make_archive(tmp: Path, version: str = NEW) -> bytes:
    src = tmp / f"src-{version}"  # one folder per version, so a test can build several archives
    make_tree(src, version, "new")
    out = tmp / f"a-{version}.tar.gz"
    with tarfile.open(out, "w:gz") as tf:
        tf.add(src / "dennshub", arcname="dennshub")
    return out.read_bytes()


def fake_github(archive: bytes, version: str = NEW, sums: bool = True, bad_sum: bool = False):
    name = f"dennshub-{version}-pi.tar.gz"
    digest = "0" * 64 if bad_sum else hashlib.sha256(archive).hexdigest()
    assets = [{"name": name, "browser_download_url": f"https://github.com/o/r/releases/download/v{version}/{name}"}]
    if sums:
        assets.append({"name": "SHA256SUMS", "browser_download_url": f"https://github.com/o/r/releases/download/v{version}/SHA256SUMS"})

    def fetch(url: str) -> bytes:
        if url.endswith("/releases/latest"):
            return json.dumps({"tag_name": f"v{version}", "draft": False, "prerelease": False, "body": "notes", "assets": assets}).encode()
        if url.endswith(name):
            return archive
        if url.endswith("SHA256SUMS"):
            return f"{digest}  {name}\n".encode()
        raise AssertionError(url)
    return fetch


CFG = {"updates": {"repo": "o/r", "channel": "stable", "enabled": True, "auto_install": True}}


class Runner:
    def __init__(self):
        self.calls = []

    def __call__(self, cmd):
        self.calls.append(cmd)
        return 0


def app_with_old(tmp: Path) -> Path:
    app = tmp / "app"
    (app / "firmware").mkdir(parents=True)
    (app / "firmware" / "marker.txt").write_text("old")
    (app / "firmware" / "requirements.txt").write_text("fastapi\n")
    (app / "scripts").mkdir()
    (app / "scripts" / "kiosk.sh").write_text("old")
    return app


# ---------- versions ----------

def test_version_ordering():
    assert u.is_newer("0.10.0", "0.9.0") and u.is_newer("v1.0.0", "0.99.9")
    assert u.is_newer("1.0.0", "1.0.0-beta.1") and not u.is_newer("1.0.0-beta.1", "1.0.0")
    assert not u.is_newer("0.6.0", "0.6.0")
    with pytest.raises(ValueError):
        u.parse_version("latest")


# ---------- GitHub ----------

def test_latest_release_stable_and_beta_skip_drafts():
    def fetch(url):
        if "per_page" in url:
            return json.dumps([{"tag_name": "v2.0.0", "draft": True},
                               {"tag_name": "v1.5.0-beta.1", "prerelease": True, "assets": []}]).encode()
        return json.dumps({"tag_name": "v1.4.0", "assets": []}).encode()
    assert u.latest_release("o/r", "stable", fetch)["version"] == "1.4.0"
    assert u.latest_release("o/r", "beta", fetch)["version"] == "1.5.0-beta.1"


def test_no_release_yet_and_bad_repo_and_network_errors():
    def not_found(url): raise urllib.error.HTTPError(url, 404, "nf", {}, None)
    def offline(url): raise urllib.error.URLError("no network")
    assert u.latest_release("o/r", "stable", not_found) is None
    assert "nicht erreichbar" in u.check(CFG, offline)["error"]
    with pytest.raises(u.UpdateError):
        u.latest_release("not a repo", "stable", not_found)


def test_check_reports_available(tmp_path):
    r = u.check(CFG, fake_github(make_archive(tmp_path)))
    assert r["available"] is True and r["latest"] == NEW and r["error"] == ""
    assert u.check(CFG, fake_github(make_archive(tmp_path, "0.0.1"), "0.0.1"))["available"] is False


# ---------- checksum + safe unpacking ----------

def test_checksum(tmp_path):
    f = tmp_path / "x.tar.gz"
    f.write_bytes(b"data")
    good = hashlib.sha256(b"data").hexdigest()
    u.verify_sha256(f, f"{good}  x.tar.gz\n", "x.tar.gz")
    with pytest.raises(u.UpdateError, match="Prüfsumme"):
        u.verify_sha256(f, f"{'0' * 64}  x.tar.gz\n", "x.tar.gz")
    with pytest.raises(u.UpdateError, match="fehlt"):
        u.verify_sha256(f, f"{good}  other.tar.gz\n", "x.tar.gz")


def _tar_with(path: Path, add):
    with tarfile.open(path, "w:gz") as tf:
        add(tf)
    return path


def test_unpacking_rejects_path_traversal_and_links(tmp_path):
    def evil(tf):
        info = tarfile.TarInfo("../evil.txt")
        info.size = 1
        tf.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(u.UpdateError, match="Unsicherer Pfad"):
        u.safe_extract(_tar_with(tmp_path / "a.tgz", evil), tmp_path / "out")

    def link(tf):
        info = tarfile.TarInfo("dennshub/link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tf.addfile(info)
    with pytest.raises(u.UpdateError, match="Unerlaubter Eintrag"):
        u.safe_extract(_tar_with(tmp_path / "b.tgz", link), tmp_path / "out2")
    assert not (tmp_path / "evil.txt").exists()


def test_unpacking_requires_hub_firmware(tmp_path):
    def empty(tf):
        info = tarfile.TarInfo("dennshub/README.md")
        info.size = 1
        tf.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(u.UpdateError, match="keine gültige"):
        u.safe_extract(_tar_with(tmp_path / "c.tgz", empty), tmp_path / "out3")


# ---------- install / rollback ----------

def test_install_replaces_files_and_keeps_a_backup(tmp_path):
    app = app_with_old(tmp_path)
    root = make_tree(tmp_path / "new", NEW, "new")
    systemd = tmp_path / "systemd"
    systemd.mkdir()
    run = Runner()
    u.install(root, NEW, app_dir=app, run=run, health=lambda v: v == NEW, systemd_dir=systemd)
    assert (app / "firmware" / "marker.txt").read_text() == "new"
    assert (app / "backup" / "firmware" / "marker.txt").read_text() == "old"
    assert (systemd / "dennshub.service").exists()
    assert ["systemctl", "restart", "dennshub.service"] in run.calls
    assert not (app / "firmware.old").exists() and not (app / "firmware.new").exists()


def test_update_installs_wlrctl_only_on_kiosk_systems_and_only_when_missing(tmp_path, monkeypatch):
    def run_install(has_kiosk, has_wlrctl):
        app = app_with_old(tmp_path / f"a{has_kiosk}{has_wlrctl}")
        root = make_tree(tmp_path / f"n{has_kiosk}{has_wlrctl}", NEW, "new")
        systemd = tmp_path / f"s{has_kiosk}{has_wlrctl}"
        systemd.mkdir()
        if has_kiosk:
            (systemd / "dennshub-kiosk.service").write_text("[Unit]\n")
        monkeypatch.setattr(u.shutil, "which", lambda name: "/usr/bin/wlrctl" if has_wlrctl else None)
        run = Runner()
        u.install(root, NEW, app_dir=app, run=run, health=lambda v: True, systemd_dir=systemd)
        return ["apt-get", "install", "-y", "-qq", "wlrctl"] in run.calls
    assert run_install(has_kiosk=True, has_wlrctl=False) is True
    assert run_install(has_kiosk=True, has_wlrctl=True) is False
    assert run_install(has_kiosk=False, has_wlrctl=False) is False  # headless install without a kiosk


def test_failed_health_check_rolls_back(tmp_path):
    app = app_with_old(tmp_path)
    root = make_tree(tmp_path / "new", NEW, "new")
    systemd = tmp_path / "systemd"
    systemd.mkdir()
    run = Runner()
    with pytest.raises(u.UpdateError, match="wiederhergestellt"):
        u.install(root, NEW, app_dir=app, run=run, health=lambda v: False, systemd_dir=systemd)
    assert (app / "firmware" / "marker.txt").read_text() == "old"  # old version is back
    assert (app / "scripts" / "kiosk.sh").read_text() == "old"
    assert run.calls.count(["systemctl", "restart", "dennshub.service"]) == 2  # new, then old again


def test_failed_pip_install_rolls_back(tmp_path):
    app = app_with_old(tmp_path)
    root = make_tree(tmp_path / "new", NEW, "new")
    state = {"first": True}

    def run(cmd):
        if "pip" in cmd and state["first"]:  # the call is: python -m pip install ...
            state["first"] = False
            return 1  # the new requirements cannot be installed
        return 0
    with pytest.raises(u.UpdateError, match="Python-Pakete"):
        u.install(root, NEW, app_dir=app, run=run, health=lambda v: True, systemd_dir=tmp_path)
    assert (app / "firmware" / "marker.txt").read_text() == "old"


# ---------- whole run ----------

def test_apply_update_end_to_end(tmp_path):
    app = app_with_old(tmp_path)
    systemd = tmp_path / "systemd"
    systemd.mkdir()
    status = u.apply_update(CFG, app_dir=app, fetch=fake_github(make_archive(tmp_path)),
                            run=Runner(), health=lambda v: True, systemd_dir=systemd)
    assert status["result"] == "ok" and status["to"] == NEW
    assert (app / "firmware" / "marker.txt").read_text() == "new"


@pytest.mark.parametrize("kwargs,message", [
    ({"bad_sum": True}, "Prüfsumme"),
    ({"sums": False}, "SHA256SUMS"),
])
def test_apply_update_refuses_unverified_archives(tmp_path, kwargs, message):
    app = app_with_old(tmp_path)
    status = u.apply_update(CFG, app_dir=app, fetch=fake_github(make_archive(tmp_path), **kwargs),
                            run=Runner(), health=lambda v: True, systemd_dir=tmp_path)
    assert status["result"] == "failed" and message in status["message"]
    assert (app / "firmware" / "marker.txt").read_text() == "old"  # nothing was installed


def test_apply_update_rejects_version_mismatch_and_up_to_date(tmp_path):
    app = app_with_old(tmp_path)
    mismatch = u.apply_update(CFG, app_dir=app, fetch=fake_github(make_archive(tmp_path, "98.0.0")),
                              run=Runner(), health=lambda v: True, systemd_dir=tmp_path)
    assert mismatch["result"] == "failed" and "passt nicht" in mismatch["message"]
    same = u.apply_update(CFG, app_dir=app, fetch=fake_github(make_archive(tmp_path, "0.0.1"), "0.0.1"),
                          run=Runner(), health=lambda v: True, systemd_dir=tmp_path)
    assert same["result"] == "none"


def test_commands_never_run_in_the_replaced_firmware_folder(monkeypatch):
    """Regression: pip failed because the service's working directory (firmware/) had been replaced by the update."""
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, "", ""

    def fake_run(cmd, **kw):
        seen.update(kw)
        return Done()
    monkeypatch.setattr(u.subprocess, "run", fake_run)
    assert u._run(["pip", "install"]) == 0
    assert seen["cwd"] == "/"


def test_status_file_roundtrip(tmp_path):
    assert u.read_status(tmp_path) is None
    u.save_status({"result": "ok", "message": "x"}, tmp_path)
    assert u.read_status(tmp_path)["result"] == "ok"


# ---------- hub API ----------

def hub_cfg(tmp_path):
    c = copy.deepcopy(DEFAULTS)
    c.update(mode="real", data_dir=str(tmp_path))
    c["auth"] = {"token": "secret"}
    c["updates"] = {"enabled": True, "repo": "o/r", "channel": "stable", "auto_install": True}
    return c


def test_api_check_and_apply_request(tmp_path):
    fetch = fake_github(make_archive(tmp_path))
    with TestClient(create_app(hub_cfg(tmp_path), update_fetch=fetch)) as c:
        assert c.post("/api/update/apply").status_code == 403  # not from loopback, no token
        auth = {"Authorization": "Bearer secret"}
        assert c.post("/api/update/apply", headers=auth).status_code == 409  # nothing known yet
        r = c.post("/api/update/check", headers=auth).json()
        assert r["available"] is True and r["latest"] == NEW
        snap = c.get("/api/update").json()
        assert snap["available"] is True and snap["status"] is None
        assert c.post("/api/update/apply", headers=auth).status_code == 202
        assert (tmp_path / "update.request").exists()  # the root path unit picks this up
        assert c.get("/api/health").json()["update"]["latest"] == NEW


def test_api_check_reports_github_problems_without_crashing(tmp_path):
    def offline(url): raise urllib.error.URLError("down")
    with TestClient(create_app(hub_cfg(tmp_path), update_fetch=offline)) as c:
        r = c.post("/api/update/check", headers={"Authorization": "Bearer secret"}).json()
        assert r["available"] is False and "nicht erreichbar" in r["error"]
