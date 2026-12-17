# Copyright (c) 2026 Cooper81 - MIT License
"""Self-update from GitHub Releases (stdlib only, so it also works when the venv is broken).

Flow: find the newest release -> download the Pi archive + SHA256SUMS -> verify the checksum -> unpack safely ->
back up the running version -> install -> restart -> health check -> roll back automatically if the new version
does not come up. Only the configured repository is ever used.

    python -m dennshub.updater --check      # print what is available (no root needed)
    python -m dennshub.updater --apply      # install it (runs as root from the systemd timer / path unit)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from . import __version__

log = logging.getLogger("dennshub.updater")

API = "https://api.github.com"
APP_DIR = Path("/opt/dennshub")
# system packages Denn's IPTV needs on the Pi (video, saved logins without a desktop)
IPTV_PACKAGES = ("libmpv2", "libsecret-1-0", "gnome-keyring", "dbus")
STATE_DIR = Path("/var/lib/dennshub")
CONFIG_FILE = Path("/etc/dennshub/config.yaml")
MAX_DOWNLOAD = 64 * 1024 * 1024
ARCHIVE_RE = re.compile(r"^dennshub-\d+\.\d+\.\d+.*-pi\.tar\.gz$")


class UpdateError(Exception):
    pass


# ---------- versions ----------

def parse_version(text: str) -> tuple:
    """'v1.2.3' / '1.2.3-beta.1' -> sortable tuple; a pre-release sorts before its final release."""
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.]+))?", text.strip())
    if not m:
        raise ValueError(f"not a version: {text!r}")
    major, minor, patch, pre = int(m[1]), int(m[2]), int(m[3]), m[4]
    return (major, minor, patch, 0 if pre else 1, pre or "")


def is_newer(candidate: str, current: str) -> bool:
    return parse_version(candidate) > parse_version(current)


# ---------- GitHub ----------

def _open(url: str, limit: int | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "dennshub-updater", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (https URLs on github.com only, see _check_url)
        data = r.read((limit or MAX_DOWNLOAD) + 1)
    if len(data) > (limit or MAX_DOWNLOAD):
        raise UpdateError("Download zu groß")
    return data


def _check_url(url: str) -> None:
    if not re.match(r"^https://(api\.github\.com|github\.com|objects\.githubusercontent\.com)/", url):
        raise UpdateError(f"Unerwartete Download-Adresse: {url[:60]}")


def latest_release(repo: str, channel: str = "stable", fetch: Callable[[str], bytes] = _open) -> dict | None:
    """Newest published release: 'stable' = latest non-prerelease, 'beta' = newest incl. prereleases."""
    if not re.match(r"^[\w.-]+/[\w.-]+$", repo):
        raise UpdateError("updates.repo muss die Form 'Besitzer/Name' haben")
    url = f"{API}/repos/{repo}/releases/latest" if channel != "beta" else f"{API}/repos/{repo}/releases?per_page=10"
    try:
        data = json.loads(fetch(url))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None  # no release published yet
        raise UpdateError(f"GitHub antwortet mit {exc.code}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"GitHub nicht erreichbar ({type(exc).__name__})")
    if isinstance(data, list):
        data = next((r for r in data if not r.get("draft")), None)
    if not data or data.get("draft"):
        return None
    tag = data.get("tag_name", "")
    try:
        parse_version(tag)
    except ValueError:
        return None
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    archive = next((n for n in assets if ARCHIVE_RE.match(n)), None)
    return {"tag": tag, "version": tag.lstrip("v"), "prerelease": bool(data.get("prerelease")),
            "notes": (data.get("body") or "")[:600], "archive": archive, "assets": assets}


def check(cfg: dict, fetch: Callable[[str], bytes] = _open) -> dict:
    """What a user/UI wants to know. Never raises."""
    u = cfg.get("updates", {})
    out = {"current": __version__, "latest": None, "available": False, "error": "", "checked": time.time(), "notes": ""}
    try:
        rel = latest_release(u.get("repo", ""), u.get("channel", "stable"), fetch)
        if rel:
            out.update(latest=rel["version"], notes=rel["notes"], available=bool(rel["archive"]) and is_newer(rel["version"], __version__))
    except UpdateError as exc:
        out["error"] = str(exc)
    return out


# ---------- verification ----------

def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_sha256(path: Path, sums_text: str, name: str) -> None:
    """SHA256SUMS lines look like '<hash>  <file>' (sha256sum format)."""
    want = None
    for line in sums_text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            want = parts[0].lower()
    if not want:
        raise UpdateError(f"{name} fehlt in SHA256SUMS")
    if sha256_of(path) != want:
        raise UpdateError("Prüfsumme stimmt nicht - Update wird NICHT installiert")


def safe_extract(archive: Path, dest: Path) -> Path:
    """Unpack without ever writing outside dest (no absolute paths, '..', links or devices)."""
    dest = dest.resolve()
    with tarfile.open(archive, "r:gz") as tf:
        for m in tf.getmembers():
            target = (dest / m.name).resolve()
            if not (target == dest or str(target).startswith(str(dest) + os.sep)):
                raise UpdateError(f"Unsicherer Pfad im Archiv: {m.name[:60]}")
            if not (m.isfile() or m.isdir()):
                raise UpdateError(f"Unerlaubter Eintrag im Archiv: {m.name[:60]}")
        for m in tf.getmembers():
            m.uid = m.gid = 0
            m.uname = m.gname = ""
            try:
                tf.extract(m, dest, filter="data")  # Python 3.12+ (also backported): strips unsafe metadata
            except TypeError:
                tf.extract(m, dest)  # older Python: the checks above already reject unsafe entries
    root = dest / "dennshub"
    if not (root / "firmware" / "dennshub" / "__init__.py").is_file():
        raise UpdateError("Archiv enthält keine gültige Hub-Firmware")
    return root


def version_in_tree(root: Path) -> str:
    m = re.search(r'__version__\s*=\s*"([^"]+)"', (root / "firmware" / "dennshub" / "__init__.py").read_text())
    if not m:
        raise UpdateError("Version im Archiv nicht lesbar")
    return m[1]


# ---------- installing ----------

def _run(cmd: list[str]) -> int:
    """Runs a command with a sane environment (systemd services start with an almost empty one) and logs why it failed."""
    env = dict(os.environ)
    env.setdefault("HOME", "/root")
    env.setdefault("LANG", "C.UTF-8")
    env.setdefault("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PIP_NO_INPUT"] = "1"
    # cwd="/": the service starts inside /opt/dennshub/firmware, which an update replaces - a deleted working
    # directory makes pip fail immediately
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env, cwd="/")
    if r.returncode != 0:
        log.error("Befehl fehlgeschlagen (Code %s): %s\n%s", r.returncode, " ".join(cmd[:4]), (r.stderr or r.stdout or "").strip()[-800:])
    return r.returncode


def _health_ok(version: str, port: int = 8080, seconds: int = 45) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as r:  # noqa: S310
                if json.loads(r.read()).get("version") == version:
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


def _swap_in(src: Path, dst: Path) -> None:
    tmp = dst.with_name(dst.name + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(src, tmp, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests", "data"))
    old = dst.with_name(dst.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if dst.exists():
        dst.rename(old)
    tmp.rename(dst)
    shutil.rmtree(old, ignore_errors=True)


def install(root: Path, new_version: str, app_dir: Path = APP_DIR, run: Callable[[list[str]], int] = _run,
            health: Callable[[str], bool] = _health_ok, systemd_dir: Path = Path("/etc/systemd/system")) -> None:
    """Replace firmware+scripts with the new tree; roll back if the new version does not become healthy."""
    try:
        os.chdir("/")  # never stay inside a folder that is about to be replaced
    except OSError:
        pass
    backup = app_dir / "backup"
    shutil.rmtree(backup, ignore_errors=True)
    backup.mkdir(parents=True)
    for name in ("firmware", "scripts"):
        if (app_dir / name).exists():
            shutil.copytree(app_dir / name, backup / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (backup / "VERSION").write_text(__version__)

    def deps(req: Path) -> None:
        python = app_dir / "venv" / "bin" / "python"
        if run([str(python), "-m", "pip", "install", "-q", "-r", str(req)]) != 0:
            raise UpdateError("Python-Pakete konnten nicht installiert werden (Details: journalctl -u dennshub-update)")

    try:
        _swap_in(root / "firmware", app_dir / "firmware")
        _swap_in(root / "scripts", app_dir / "scripts")
        for sh in (app_dir / "scripts").glob("*.sh"):
            sh.chmod(0o755)
        run(["usermod", "-aG", "video,input,render,audio", "dennshub"])  # apps need sound; harmless if already a member
        if (systemd_dir / "dennshub-kiosk.service").exists() and shutil.which("wlrctl") is None:
            run(["apt-get", "install", "-y", "-qq", "wlrctl"])  # hides the mouse pointer in the kiosk; best effort
        if (systemd_dir / "dennshub-kiosk.service").exists():
            lacking = [p for p in IPTV_PACKAGES if run(["dpkg", "-s", p]) != 0]
            if lacking:
                run(["apt-get", "install", "-y", "-qq", *lacking])  # best effort: only needed for the IPTV app
        if (systemd_dir / "dennshub-kiosk.service").exists() and (app_dir / "scripts" / "setup-audio.sh").exists():
            run(["bash", str(app_dir / "scripts" / "setup-audio.sh")])  # HDMI speakers as sound default; best effort
        deps(app_dir / "firmware" / "requirements.txt")
        changed = False
        for unit in (root / "packaging" / "systemd").glob("*"):
            target = systemd_dir / unit.name
            if not target.exists() or target.read_bytes() != unit.read_bytes():
                shutil.copy2(unit, target)
                changed = True
        if changed:
            run(["systemctl", "daemon-reload"])
            for unit in (root / "packaging" / "systemd").glob("*"):  # new timers/paths of this release
                if unit.suffix in (".timer", ".path") or unit.name == "dennshub-audio.service":
                    run(["systemctl", "enable", "--now", unit.name])
        if run(["systemctl", "restart", "dennshub.service"]) != 0 or not health(new_version):
            raise UpdateError("Neue Version startet nicht")
    except Exception as exc:
        log.error("Update fehlgeschlagen (%s) - stelle %s wieder her", exc, __version__)
        for name in ("firmware", "scripts"):
            if (backup / name).exists():
                _swap_in(backup / name, app_dir / name)
        try:
            deps(app_dir / "firmware" / "requirements.txt")
        except UpdateError:
            pass
        run(["systemctl", "restart", "dennshub.service"])
        raise UpdateError(f"{exc} - alte Version {__version__} wurde wiederhergestellt") from exc
    # the kiosk browser must reload the new web files
    if run(["systemctl", "is-active", "--quiet", "dennshub-kiosk.service"]) == 0:
        run(["systemctl", "restart", "dennshub-kiosk.service"])


def apply_update(cfg: dict, state_dir: Path = STATE_DIR, app_dir: Path = APP_DIR, fetch=_open, **kw) -> dict:
    """Full update run. Writes update-status.json so the UI/API can show the result."""
    status = {"time": time.time(), "from": __version__, "to": None, "result": "none", "message": ""}
    try:
        u = cfg.get("updates", {})
        rel = latest_release(u.get("repo", ""), u.get("channel", "stable"), fetch)
        if not rel or not rel["archive"] or not is_newer(rel["version"], __version__):
            status["message"] = "Bereits aktuell"
            return status
        status["to"] = rel["version"]
        if "SHA256SUMS" not in rel["assets"]:
            raise UpdateError("Release enthält keine SHA256SUMS - Update wird NICHT installiert")
        for url in (rel["assets"][rel["archive"]], rel["assets"]["SHA256SUMS"]):
            _check_url(url)
        with tempfile.TemporaryDirectory(prefix="dennshub-update-") as tmp:
            tmp = Path(tmp)
            archive = tmp / rel["archive"]
            archive.write_bytes(fetch(rel["assets"][rel["archive"]]))
            verify_sha256(archive, fetch(rel["assets"]["SHA256SUMS"]).decode("utf-8", "ignore"), rel["archive"])
            root = safe_extract(archive, tmp / "x")
            if version_in_tree(root) != rel["version"]:
                raise UpdateError("Version im Archiv passt nicht zum Release")
            install(root, rel["version"], app_dir=app_dir, **kw)
        status.update(result="ok", message=f"Aktualisiert auf {rel['version']}")
    except UpdateError as exc:
        status.update(result="failed", message=str(exc))
    except Exception as exc:  # never leave the hub half-updated without a message
        log.exception("update crashed")
        status.update(result="failed", message=f"Unerwarteter Fehler: {type(exc).__name__}")
    return status


def save_status(status: dict, state_dir: Path = STATE_DIR) -> None:
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "update-status.json").write_text(json.dumps(status))
    except OSError:
        log.warning("could not write update status", exc_info=True)


def read_status(state_dir: Path = STATE_DIR) -> dict | None:
    try:
        return json.loads((state_dir / "update-status.json").read_text())
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dennshub.updater")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("-c", "--config", default=str(CONFIG_FILE))
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from .config import load_config
    cfg = load_config(args.config)
    if args.check or not args.apply:
        print(json.dumps(check(cfg), indent=2))
        return 0
    request = STATE_DIR / "update.request"
    manual = request.exists()  # written by the hub when you press "update now" (Companion / API)
    request.unlink(missing_ok=True)
    u = cfg["updates"]
    if not u.get("enabled", True) or (not u.get("auto_install", True) and not manual):
        log.info("Updates sind für den automatischen Lauf abgeschaltet")
        return 0
    status = apply_update(cfg)
    save_status(status)
    log.info("%s", status["message"])
    return 0 if status["result"] != "failed" else 1


if __name__ == "__main__":
    sys.exit(main())
