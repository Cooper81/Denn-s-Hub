# Copyright (c) 2026 Cooper81 - MIT License
"""Installs apps from a URL (Windows editor -> hub): web apps and Linux arm64 programs.

Safety rules:
- Everything lands in the hub's own data folder and runs as the unprivileged hub user. No root, no system changes.
- Web apps are only a URL (http/https) that Chromium opens fullscreen; nothing is downloaded or run.
- Programs are checked before they are registered: https/http download with a size limit, optional SHA-256, ELF
  architecture must be aarch64, archives are extracted with path and link checks and size limits.
- The hub builds the start command itself; the API never accepts a command line.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tarfile
import time
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx

log = logging.getLogger("dennshub.appinstall")

MAX_DOWNLOAD = 700 * 1024 * 1024
MAX_EXTRACTED = 2 * 1024 * 1024 * 1024
MAX_FILES = 50_000
EM_AARCH64 = 183


class InstallError(Exception):
    """Short, user-readable German message."""


# ---------- checks ----------

def validate_url(url: str, schemes=("http", "https")) -> str:
    url = (url or "").strip()
    if not url or len(url) > 500 or re.search(r"[\s\x00-\x1f\x7f]", url):
        raise InstallError("Die Adresse ist leer, zu lang oder enthaelt Leerzeichen")
    parts = urlsplit(url)
    if parts.scheme not in schemes or not parts.hostname:
        raise InstallError("Die Adresse muss mit " + " oder ".join(f"{s}://" for s in schemes) + " beginnen")
    if parts.username or parts.password:
        raise InstallError("Zugangsdaten gehoeren nicht in die Adresse")
    return url


def validate_sha256(value: str | None) -> str | None:
    value = (value or "").strip().lower()
    if not value:
        return None
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise InstallError("SHA-256: 64 Hexzeichen erwartet")
    return value


def make_app_id(title: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:24] or "app"
    cand, n = base, 2
    while cand in taken:
        cand, n = f"{base}-{n}", n + 1
    return cand


def elf_machine(path: Path) -> int | None:
    """e_machine of an ELF file (183 = aarch64) or None when the file is not ELF."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(20)
    except OSError:
        return None
    if len(head) < 20 or head[:4] != b"\x7fELF":
        return None
    return int.from_bytes(head[18:20], "little" if head[5] == 1 else "big")


def is_appimage(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            head = fh.read(11)
    except OSError:
        return False
    return head[:4] == b"\x7fELF" and head[8:11] == b"AI\x02"


def _startable(path: Path) -> bool:
    """aarch64 program or a script with a shebang."""
    machine = elf_machine(path)
    if machine is not None:
        return machine == EM_AARCH64
    try:
        with open(path, "rb") as fh:
            return fh.read(2) == b"#!"
    except OSError:
        return False


# ---------- archives ----------

def _inside(base: Path, target: Path) -> bool:
    base, target = base.resolve(), target.resolve()
    return target == base or base in target.parents


def _mode(mode: int) -> int:
    return 0o755 if mode & 0o111 else 0o644  # no setuid/setgid, no odd bits


def safe_extract(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    total, count = 0, 0
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                name = info.filename
                if name.startswith(("/", "\\")) or ".." in Path(name).parts or re.match(r"^[A-Za-z]:", name):
                    raise InstallError("Unerlaubter Pfad im Archiv")
                count += 1
                total += info.file_size
                if count > MAX_FILES or total > MAX_EXTRACTED:
                    raise InstallError("Das Archiv ist zu gross")
                if (info.external_attr >> 28) == 0xA:  # symlink entry
                    continue
                target = dest / name
                if not _inside(dest, target):
                    raise InstallError("Unerlaubter Pfad im Archiv")
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.chmod(target, _mode(info.external_attr >> 16))
        return
    try:
        tf = tarfile.open(archive)
    except tarfile.TarError:
        raise InstallError("Das ist kein unterstuetztes Archiv (tar.gz, tar.xz, zip) und kein arm64-Programm")
    with tf:
        for m in tf.getmembers():
            if m.name.startswith("/") or ".." in Path(m.name).parts:
                raise InstallError("Unerlaubter Pfad im Archiv")
            count += 1
            total += max(0, m.size)
            if count > MAX_FILES or total > MAX_EXTRACTED:
                raise InstallError("Das Archiv ist zu gross")
            target = dest / m.name
            if not _inside(dest, target):
                raise InstallError("Unerlaubter Pfad im Archiv")
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif m.isreg():
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(m)
                with open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.chmod(target, _mode(m.mode))
            elif m.issym():
                link = Path(m.linkname)
                if link.is_absolute() or not _inside(dest, target.parent / link):
                    raise InstallError("Unerlaubter Verweis im Archiv")
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.symlink(m.linkname, target)
                except OSError:
                    pass
            # hard links, devices, fifos: skipped on purpose


def find_entry(root: Path, hint: str | None, app_id: str) -> tuple[Path, str]:
    """Returns (program root, start file relative to it)."""
    kids = [p for p in root.iterdir()]
    if len(kids) == 1 and kids[0].is_dir():
        root = kids[0]  # archives usually hold one top folder
    if hint:
        rel = Path(hint.replace("\\", "/"))
        if rel.is_absolute() or ".." in rel.parts:
            raise InstallError("Startdatei: nur ein Pfad innerhalb des Programms")
        target = root / rel
        if not target.is_file() or not _inside(root, target):
            raise InstallError(f"Startdatei „{hint}“ nicht im Archiv gefunden")
        if not _startable(target):
            raise InstallError("Die Startdatei ist kein arm64-Programm (und kein Skript)")
        os.chmod(target, 0o755)
        return root, rel.as_posix()
    found = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink() or len(path.relative_to(root).parts) > 3:
            continue
        if re.search(r"\.so(\.|$)", path.name) or not os.access(path, os.X_OK):
            continue
        if elf_machine(path) == EM_AARCH64:
            found.append(path.relative_to(root).as_posix())
    if len(found) == 1:
        return root, found[0]
    named = [f for f in found if Path(f).name.lower().replace("_", "-").startswith(app_id.split("-")[0])]
    if len(named) == 1:
        return root, named[0]
    if not found:
        raise InstallError("Kein arm64-Programm im Archiv gefunden (ist es fuer den Raspberry Pi gebaut?)")
    raise InstallError("Mehrere Programme gefunden, bitte die Startdatei angeben: " + ", ".join(found[:5]))


def parse_sums(text: str) -> dict[str, str]:
    """`<sha256>  <file>` lines (sha256sum format) -> {file: sha256}."""
    out = {}
    for line in text.splitlines():
        m = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+?)\s*", line)
        if m:
            out[m.group(2)] = m.group(1).lower()
    return out


# ---------- registry (apps.json) ----------

def registry_path(data_dir: Path) -> Path:
    return Path(data_dir) / "apps.json"


def load_records(data_dir: Path) -> list[dict]:
    try:
        data = json.loads(registry_path(data_dir).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except Exception as exc:
        log.error("Ignoring broken %s (%s)", registry_path(data_dir), exc)
        return []
    return [r for r in data if isinstance(r, dict) and re.fullmatch(r"[a-z0-9-]{1,30}", str(r.get("id", "")))]


def save_records(data_dir: Path, records: list[dict]) -> None:
    path = registry_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def browser_binary() -> str:
    return shutil.which("chromium") or shutil.which("chromium-browser") or "chromium"


def build_app(rec: dict, data_dir: Path) -> dict | None:
    """AppManager entry for a stored record; the command line is built here, never taken from the record."""
    data_dir = Path(data_dir)
    app = {"id": rec["id"], "title": str(rec.get("title", rec["id"]))[:40], "icon": rec.get("icon", "apps"),
           "colors": rec.get("colors", ["#22d3ee", "#8b5cf6"]), "installed": True, "kind": rec.get("kind"),
           "description": "Web-App" if rec.get("kind") == "web" else "Installiertes Programm"}
    if rec.get("kind") == "web":
        try:
            url = validate_url(rec.get("url", ""))
        except InstallError:
            return None
        browser = browser_binary()
        # --app (not --kiosk): the window keeps a title bar with a close button, so the touch display has a way back
        app["command"] = [browser, f"--app={url}", "--ozone-platform=wayland", "--noerrdialogs", "--disable-infobars", "--no-first-run",
                          "--disable-session-crashed-bubble", "--disable-translate", "--password-store=basic",
                          f"--user-data-dir={data_dir / 'webapps' / rec['id']}"]
        app["requires"] = [browser]
        app["hint"] = "Chromium fehlt: sudo apt install chromium"
        app["url"] = url
        return app
    if rec.get("kind") == "binary":
        root = data_dir / "apps" / rec["id"]
        entry = Path(str(rec.get("entry", "")))
        if not rec.get("entry") or entry.is_absolute() or ".." in entry.parts:
            return None
        exe = root / entry
        app["command"] = [str(exe)]
        app["requires"] = [str(exe)]
        app["env"] = {"APPIMAGE_EXTRACT_AND_RUN": "1"} if rec.get("appimage") else {}
        app["hint"] = "Programm neu installieren (Editor > App installieren)"
        app["url"] = rec.get("source_url", "")
        return app
    return None


# ---------- download ----------

class Installer:
    """Runs one install at a time and reports progress for the editor."""

    def __init__(self, data_dir: str | Path, client_factory=None):
        self.data_dir = Path(data_dir)
        self._client_factory = client_factory or (lambda: httpx.Client(timeout=httpx.Timeout(30.0, read=60.0), follow_redirects=True,
                                                                       max_redirects=5, headers={"User-Agent": "DennsHub"}))
        self.status = {"state": "idle", "message": "", "percent": None, "app": None}

    @property
    def busy(self) -> bool:
        return self.status["state"] == "running"

    def _set(self, **kw) -> None:
        self.status.update(kw)

    def begin(self, message: str, app_id: str | None = None) -> None:
        if self.busy:
            raise InstallError("Es laeuft schon eine Installation")
        self._set(state="running", message=message, percent=0, app=app_id)

    def finish(self, app_id: str, message: str = "Installiert") -> None:
        self._set(state="done", message=message, percent=100, app=app_id)

    def fail(self, message: str) -> None:
        self._set(state="error", message=message, percent=None, app=None)

    def _download(self, url: str, sha256: str | None) -> Path:
        tmp_dir = self.data_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        target = tmp_dir / "download.bin"
        free = shutil.disk_usage(tmp_dir).free
        digest = hashlib.sha256()
        done = 0
        try:
            with self._client_factory() as client, client.stream("GET", url) as r:
                if r.status_code >= 400:
                    raise InstallError(f"Der Server antwortet mit {r.status_code}")
                size = int(r.headers.get("content-length") or 0)
                if size > MAX_DOWNLOAD:
                    raise InstallError(f"Die Datei ist zu gross ({size // 1_000_000} MB, erlaubt {MAX_DOWNLOAD // 1_000_000} MB)")
                if size and free < size * 3:
                    raise InstallError("Zu wenig freier Speicherplatz auf dem Pi")
                with open(target, "wb") as fh:
                    for chunk in r.iter_bytes(1 << 16):
                        done += len(chunk)
                        if done > MAX_DOWNLOAD:
                            raise InstallError("Die Datei ist zu gross")
                        fh.write(chunk)
                        digest.update(chunk)
                        if size:
                            self._set(percent=min(90, int(done * 90 / size)))
        except httpx.HTTPError as exc:
            raise InstallError(f"Download fehlgeschlagen ({type(exc).__name__})")
        if done == 0:
            raise InstallError("Die Datei ist leer")
        if sha256 and digest.hexdigest() != sha256:
            raise InstallError("Die Pruefsumme (SHA-256) stimmt nicht - die Datei wird nicht installiert")
        self._sha = digest.hexdigest()
        return target

    def install_binary(self, app_id: str, url: str, sha256: str | None, entry_hint: str | None) -> dict:
        """Blocking (run it in a thread). Returns the stored record. The caller has called begin()."""
        apps_dir = self.data_dir / "apps"
        stage, final = apps_dir / f"{app_id}.new", apps_dir / app_id
        download = None
        try:
            self._set(message="Lade herunter …")
            download = self._download(url, sha256)
            self._set(message="Pruefe und entpacke …", percent=92)
            if stage.exists():
                shutil.rmtree(stage)
            stage.mkdir(parents=True)
            appimage = False
            if elf_machine(download) is not None:  # a single program (e.g. AppImage)
                if elf_machine(download) != EM_AARCH64:
                    raise InstallError("Das Programm ist nicht fuer arm64 (Raspberry Pi) gebaut")
                appimage = is_appimage(download)
                shutil.move(str(download), stage / "app")
                os.chmod(stage / "app", 0o755)
                root, entry = stage, "app"
            else:
                safe_extract(download, stage)
                root, entry = find_entry(stage, entry_hint, app_id)
            old = None
            if final.exists():
                old = apps_dir / f"{app_id}.old"
                shutil.rmtree(old, ignore_errors=True)
                os.replace(final, old)
            os.replace(root, final) if root != stage else os.replace(stage, final)
            if old:
                shutil.rmtree(old, ignore_errors=True)
            if stage.exists():
                shutil.rmtree(stage, ignore_errors=True)
            return {"kind": "binary", "entry": entry, "appimage": appimage, "source_url": url, "sha256": self._sha,
                    "installed_at": int(time.time())}
        except InstallError:
            raise
        except OSError as exc:
            raise InstallError(f"Installation fehlgeschlagen ({exc.strerror or exc})")
        finally:
            if download and Path(download).exists():
                Path(download).unlink(missing_ok=True)
            shutil.rmtree(stage, ignore_errors=True)

    def install_from_release(self, app_id: str, repo: str, asset_suffix: str, entry: str | None) -> str:
        """Blocking. Newest GitHub release of `repo`: downloads the asset ending in `asset_suffix`, checks it against the
        release's SHA256SUMS file and installs it as `app_id`. Returns the release tag. The caller has called begin()."""
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo or ""):
            raise InstallError("Ungueltiges Repository")
        self._set(message="Suche die neueste Version …", percent=0)
        try:
            with self._client_factory() as client:
                r = client.get(f"https://api.github.com/repos/{repo}/releases/latest", headers={"Accept": "application/vnd.github+json"})
                if r.status_code == 404:
                    raise InstallError("Keine veroeffentlichte Version gefunden")
                if r.status_code >= 400:
                    raise InstallError(f"GitHub antwortet mit {r.status_code}")
                rel = r.json()
                assets = {a.get("name", ""): a.get("browser_download_url", "") for a in rel.get("assets", [])}
                name = next((n for n in assets if n.endswith(asset_suffix)), None)
                if not name:
                    raise InstallError(f"Die Version {rel.get('tag_name', '?')} enthaelt keine Datei „{asset_suffix}“")
                sums_name = next((n for n in assets if n.upper().startswith("SHA256SUMS")), None)
                sha = None
                if sums_name:
                    rs = client.get(validate_url(assets[sums_name]))
                    if rs.status_code < 400:
                        sha = parse_sums(rs.text).get(name)
        except httpx.HTTPError as exc:
            raise InstallError(f"GitHub nicht erreichbar ({type(exc).__name__})")
        if not sha:
            raise InstallError("Die Version hat keine Pruefsumme (SHA256SUMS) fuer diese Datei - Installation abgebrochen")
        tag = str(rel.get("tag_name", "?"))
        self._set(message=f"Lade {tag} herunter …")
        self.install_binary(app_id, validate_url(assets[name]), sha, entry)
        return tag

    def remove_files(self, rec: dict) -> None:
        for sub in ("apps", "webapps"):
            shutil.rmtree(self.data_dir / sub / rec["id"], ignore_errors=True)
        for suffix in (".new", ".old"):
            shutil.rmtree(self.data_dir / "apps" / (rec["id"] + suffix), ignore_errors=True)
