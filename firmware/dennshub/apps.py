# Copyright (c) 2026 Cooper81 - MIT License
"""Starts and stops apps (e.g. Denn's IPTV) on the touch display.

An app is a program from config.yaml (which only root can edit). The API only ever refers to an app by its id, so nobody
can start an arbitrary command over the network. The app opens fullscreen in the same cage session as the dashboard and
the dashboard is visible again when the app exits.
"""
from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from . import appinstall as inst

log = logging.getLogger("dennshub.apps")


class AppError(Exception):
    """User-readable problem; .code is the HTTP status to answer with."""

    def __init__(self, message: str, code: int = 409):
        super().__init__(message)
        self.code = code


PARK_DELAYS = (1, 2, 3, 6, 12)  # seconds between the nudges: apps need different times to open their window


def park_pointer(env: dict, running, delays=PARK_DELAYS, run=subprocess.run, sleep=time.sleep) -> None:
    """cage draws its pointer in the middle of the screen, on top of web pages and programs that do not hide it.
    Pushing it into the bottom right corner leaves only its tip pixel on screen. Needs wlrctl; best effort."""
    for delay in delays:
        sleep(delay)
        if not running():
            return
        try:
            run(["wlrctl", "pointer", "move", "10000", "10000"], env=env, timeout=5, check=False,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return


def tile_id(app_id: str) -> str:
    return f"app_{app_id}"


class AppManager:
    def __init__(self, cfg: dict, popen=subprocess.Popen):
        self.apps = {a["id"]: a for a in cfg.get("apps", [])}
        self._popen = popen
        self._procs: dict[str, subprocess.Popen] = {}
        self._last_exit: dict[str, tuple[int, float]] = {}
        self._log_dir = Path(cfg.get("data_dir", "./data"))
        self._port = int(cfg.get("port", 8080))
        # apps installed from the editor (data_dir/apps.json); the command line is rebuilt here from the record
        self.records = [r for r in inst.load_records(self._log_dir) if r["id"] not in self.apps]
        for rec in list(self.records):
            app = inst.build_app(rec, self._log_dir)
            if app is None:
                log.error("Ignoring invalid installed app %r", rec.get("id"))
                self.records.remove(rec)
            else:
                self.apps[rec["id"]] = app

    # ---------- state ----------

    def _missing(self, app: dict) -> str | None:
        """First required program that is not there. "requires" (a path/name or a list) defaults to the command itself;
        it lets an app be started through a wrapper (e.g. with a keyring) and still be checked for its real files.
        "requires_any" lists alternative places of the program ({data_dir} is replaced): one of them must exist."""
        any_of = [str(i).replace("{data_dir}", str(self._log_dir)) for i in app.get("requires_any") or []]
        if any_of and not any(Path(i).is_file() for i in any_of):
            return any_of[0]
        req = app.get("requires") or (None if any_of else app["command"][0])
        for item in ([req] if isinstance(req, str) else list(req or [])):
            if not (Path(item).is_file() if os.path.isabs(item) else shutil.which(item) is not None):
                return item
        return None

    def program_dirs(self, app_id: str) -> list[Path]:
        """Folders that hold the app's program (where a logo shipped with it can be found)."""
        app = self.apps.get(app_id, {})
        files = [str(i).replace("{data_dir}", str(self._log_dir)) for i in app.get("requires_any") or []]
        if app.get("installed") and app.get("kind") == "binary":
            return [self._log_dir / "apps" / app_id]
        return [Path(f).parent for f in files if Path(f).is_file()]

    def installable(self, app: dict) -> bool:
        """The program itself is absent and the app has a release source: the display can offer to install it."""
        any_of = [str(i).replace("{data_dir}", str(self._log_dir)) for i in app.get("requires_any") or []]
        return bool(app.get("install")) and bool(any_of) and not any(Path(i).is_file() for i in any_of)

    def running(self, app_id: str) -> bool:
        proc = self._procs.get(app_id)
        if proc is None:
            return False
        code = proc.poll()
        if code is None:
            return True
        self._procs.pop(app_id, None)
        self._last_exit[app_id] = (code, time.time())  # remembered so a crash can be shown on the tile
        return False

    def any_running(self) -> str | None:
        return next((a for a in self.apps if self.running(a)), None)

    def log_path(self, app_id: str) -> Path:
        return self._log_dir / f"app-{app_id}.log"

    def payload(self, app_id: str) -> dict:
        """The tile for the Apps page."""
        app = self.apps[app_id]
        desc = app.get("description", "")
        if self.running(app_id):
            return dict(value=1, unit="", percent=None, text="Läuft", sub="Tippen zum Beenden", level="ok", details=[
                {"label": "Status", "value": "läuft"}, {"label": "Beenden", "value": "Kachel antippen oder Home Assistant"}])
        code, when = self._last_exit.get(app_id, (0, 0.0))
        if code != 0 and time.time() - when < 90:
            return dict(value=0, unit="", percent=None, text="Abgestürzt", sub=f"Beendet mit Code {code}", level="crit", details=[
                {"label": "Beendet mit Code", "value": str(code)}, {"label": "Protokoll", "value": str(self.log_path(app_id))}])
        if self.installable(app):
            return dict(value=0, unit="", percent=None, text="Installieren", sub="Antippen zum Installieren", level="warn",
                        installable=True, details=[{"label": "Status", "value": "noch nicht installiert"}])
        missing = self._missing(app)
        if missing:
            return dict(value=0, unit="", percent=None, text="Nicht installiert", sub=f"Fehlt: {Path(missing).name}", level="warn",
                        details=[{"label": "Fehlt", "value": missing}, {"label": "Hinweis", "value": app.get("hint", "Siehe Anleitung")}])
        return dict(value=0, unit="", percent=None, text="Starten", sub=desc or "Antippen zum Starten", level="ok", details=[
            {"label": "Programm", "value": app["command"][0]}])

    # ---------- installed apps ----------

    def is_installed(self, app_id: str) -> bool:
        return any(r["id"] == app_id for r in self.records)

    def register(self, rec: dict) -> dict:
        """Adds (or replaces) an installed app and remembers it."""
        if rec["id"] in self.apps and not self.is_installed(rec["id"]):
            raise AppError("Diese ID gehoert zu einer App aus config.yaml", 409)
        app = inst.build_app(rec, self._log_dir)
        if app is None:
            raise AppError("Ungueltiger App-Eintrag", 422)
        self.records = [r for r in self.records if r["id"] != rec["id"]] + [rec]
        self.apps[rec["id"]] = app
        inst.save_records(self._log_dir, self.records)
        return app

    def unregister(self, app_id: str) -> dict:
        rec = next((r for r in self.records if r["id"] == app_id), None)
        if rec is None:
            raise AppError("Nur installierte Apps lassen sich entfernen (Apps aus config.yaml nicht)", 409)
        self.stop(app_id)
        self.records = [r for r in self.records if r["id"] != app_id]
        self.apps.pop(app_id, None)
        self._last_exit.pop(app_id, None)
        inst.save_records(self._log_dir, self.records)
        return rec

    # ---------- actions ----------

    def launch(self, app_id: str) -> None:
        app = self.apps.get(app_id)
        if app is None:
            raise AppError(f"Unbekannte App: {app_id}", 404)
        other = self.any_running()
        if other:
            raise AppError("Es läuft schon eine App – erst beenden" if other != app_id else "Die App läuft bereits")
        missing = self._missing(app)
        if missing:
            raise AppError(f"{app.get('title', app_id)} ist nicht installiert (fehlt: {missing}). {app.get('hint', '')}".strip())

        env = dict(os.environ)
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{uid}")  # the kiosk session of the same user
        env.setdefault("WAYLAND_DISPLAY", "wayland-0")
        env.setdefault("HOME", str(self._log_dir))
        env["GDK_BACKEND"] = "wayland"
        env["DENNS_HUB_URL"] = f"http://127.0.0.1:{self._port}"  # lets an app talk to the hub (e.g. to update itself)
        self._hide_cursor(env)
        env.update({str(k): str(v) for k, v in app.get("env", {}).items()})
        exe = app["command"][0]
        cwd = str(Path(exe).parent) if os.path.isabs(exe) else None
        try:
            self._log_dir.mkdir(parents=True, exist_ok=True)
            logfile = open(self.log_path(app_id), "wb")
        except OSError:
            logfile = subprocess.DEVNULL
        try:
            self._procs[app_id] = self._popen(app["command"], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=logfile,
                                              stderr=subprocess.STDOUT, start_new_session=(os.name == "posix"))
        except OSError as exc:
            raise AppError(f"Start fehlgeschlagen: {exc.strerror or exc}", 500)
        self._last_exit.pop(app_id, None)
        log.info("App %s gestartet (pid %s)", app_id, self._procs[app_id].pid)
        if shutil.which("wlrctl"):
            proc = self._procs[app_id]
            threading.Thread(target=park_pointer, args=(env, lambda: proc.poll() is None), daemon=True).start()

    def _hide_cursor(self, env: dict) -> None:
        """Touch kiosk: give GTK apps the transparent cursor theme shipped with the hub (best effort)."""
        themes = Path(__file__).resolve().parents[2] / "scripts" / "cursors"
        if not (themes / "dennshub-blank").is_dir():
            return
        env["XCURSOR_THEME"] = "dennshub-blank"
        env["XCURSOR_PATH"] = f"{themes}:/usr/share/icons"
        try:
            gtk = Path(env["HOME"]) / ".config" / "gtk-3.0"
            gtk.mkdir(parents=True, exist_ok=True)
            (gtk / "settings.ini").write_text("[Settings]\ngtk-cursor-theme-name=dennshub-blank\n", encoding="utf-8")
        except OSError:
            pass

    def stop(self, app_id: str | None = None) -> list[str]:
        """Stops one app or (no id) all running apps. Returns the ids that were stopped."""
        stopped = []
        for aid in ([app_id] if app_id else list(self.apps)):
            proc = self._procs.get(aid)
            if proc is None or proc.poll() is not None:
                continue
            self._signal(proc, signal.SIGTERM)
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self._signal(proc, getattr(signal, "SIGKILL", signal.SIGTERM))
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    log.error("App %s reagiert nicht auf Beenden", aid)
            self._procs.pop(aid, None)
            self._last_exit.pop(aid, None)  # stopped on purpose, not a crash
            stopped.append(aid)
        return stopped

    @staticmethod
    def _signal(proc, sig) -> None:
        try:
            if os.name == "posix":
                os.killpg(proc.pid, sig)  # the whole group: Flutter apps may start helper processes
            else:
                proc.terminate() if sig == signal.SIGTERM else proc.kill()
        except (ProcessLookupError, PermissionError, OSError):
            pass
