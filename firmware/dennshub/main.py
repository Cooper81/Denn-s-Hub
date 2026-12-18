# Copyright (c) 2026 Cooper81 - MIT License
"""Denn's Hub backend: FastAPI + WebSocket, serves the touch UI."""
from __future__ import annotations

import argparse
import asyncio
import hmac
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from . import appinstall as inst
from . import updater as upd
from .apps import AppError, AppManager, tile_id as app_tile_id
from .config import load_config
from .display import DisplayController
from .homeassistant import HAError, HASource
from .icons import TYPES as ICON_TYPES, Icons
from .mqtt_bridge import MqttBridge
from .proxmox import ProxmoxError, ProxmoxSource, guest_tile
from .sources import MockSources, PiSources
from .store import TileError, TileStore
from .touchexit import TouchExit

log = logging.getLogger("dennshub")
WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class LayoutBody(BaseModel):
    page: str
    order: list[str]


class DisplayBody(BaseModel):
    on: bool


class TileChangeBody(BaseModel):
    title: str | None = None
    colors: list[str] | None = None
    warn: float | None = None
    crit: float | None = None
    icon: str | None = None
    hidden: bool | None = None


class AppChangeBody(BaseModel):
    url: str | None = None       # web apps: new address
    icon_url: str | None = None  # picture for the tile; "" = use the app's own again


class InstallBody(BaseModel):
    kind: str                       # "web" | "binary"
    title: str
    url: str
    icon_url: str | None = None     # optional picture for the tile
    sha256: str | None = None       # optional, strongly recommended for programs
    entry: str | None = None        # optional start file inside an archive


SYSTEM_ACTIONS = ("restart-hub", "reboot", "poweroff")


def create_app(cfg: dict, pve_transport=None, mqtt_factory=None, display_runner=None, update_fetch=None,
               app_popen=None, install_client=None) -> FastAPI:
    store = TileStore(cfg)
    apps = AppManager(cfg, popen=app_popen) if app_popen else AppManager(cfg)
    installer = inst.Installer(cfg["data_dir"], client_factory=install_client)
    bg_tasks: set = set()
    icons = Icons(cfg["data_dir"], client_factory=install_client)
    mock = cfg["mode"] == "mock"
    update_conf = cfg.get("updates", {})
    update_state = {"enabled": bool(update_conf.get("enabled")) and not mock, "current": __version__, "latest": None,
                    "available": False, "error": "", "checked": None, "notes": ""}
    fetch = update_fetch or upd._open
    sources = MockSources(cfg) if mock else PiSources()
    clients: set[WebSocket] = set()
    display = DisplayController(cfg, runner=display_runner)
    bridge: MqttBridge | None = None
    mqtt_conf = cfg.get("mqtt", {})
    mqtt_state = {"enabled": bool(mqtt_conf.get("enabled")), "error": ""}

    # Proxmox is only polled in real mode (mock mode has demo tiles)
    pve_conf = cfg.get("proxmox", {})
    pve: ProxmoxSource | None = None
    pve_state = {"enabled": False, "ok": None, "error": ""}
    if not mock and pve_conf.get("enabled"):
        pve_state["enabled"] = True
        if pve_conf.get("url") and pve_conf.get("token_id") and pve_conf.get("token_secret"):
            pve = ProxmoxSource(pve_conf, transport=pve_transport)
        else:
            pve_state.update(ok=False, error="url, token_id oder token_secret fehlt in config.yaml")
            log.error("proxmox.enabled is true but %s", pve_state["error"])

    # Home Assistant values for custom tiles (REST API + long-lived token, only in real mode)
    ha_conf = cfg.get("homeassistant", {})
    ha: HASource | None = None
    ha_state = {"enabled": bool(ha_conf.get("enabled")) and not mock, "ok": None, "error": ""}
    if ha_state["enabled"]:
        if ha_conf.get("url") and ha_conf.get("token"):
            ha = HASource(ha_conf)
        else:
            ha_state.update(ok=False, error="url oder token fehlt in config.yaml")
            log.error("homeassistant.enabled is true but %s", ha_state["error"])

    def full_snapshot() -> dict:
        return {**store.snapshot(), "version": __version__, "mode": cfg["mode"], "theme": cfg["theme"],
                "display": {"on": display.on, "mode": display.mode},
                "update": {"available": update_state["available"], "version": update_state["latest"]}}

    async def broadcast() -> None:
        snap = full_snapshot()
        for ws in list(clients):
            try:
                await ws.send_json(snap)
            except Exception:
                clients.discard(ws)

    def refresh_apps() -> None:
        for app_id in apps.apps:
            if app_tile_id(app_id) in store.defs:
                payload = apps.payload(app_id)
                if installer.busy and installer.status.get("app") == app_id:  # show the progress on the tile
                    word = "Installiere …" if payload.get("installable") else "Aktualisiere …"
                    payload = dict(payload, text=word, sub=installer.status.get("message", ""), level="ok", installable=False)
                picture = icons.path_for(app_id, apps.program_dirs(app_id))
                if picture:  # the version in the address makes the display reload a changed picture
                    payload = dict(payload, image=f"/api/apps/{app_id}/icon?v={picture.stat().st_mtime_ns}")
                store.update(app_tile_id(app_id), payload)

    def custom_hints() -> None:
        """Custom tiles whose source is not configured say so instead of staying empty."""
        for d in store.custom_of("ha") if ha is None else []:
            store.update(d["id"], dict(value=0, unit="", percent=None, text="–", sub="Home Assistant nicht eingerichtet",
                                       level="warn", details=[{"label": "Hinweis", "value": "homeassistant: in config.yaml aktivieren (url, token)"}]))
        for d in store.custom_of("pve_guest") if pve is None else []:
            store.update(d["id"], dict(value=0, unit="", percent=None, text="–", sub="Proxmox nicht eingerichtet",
                                       level="warn", details=[{"label": "Hinweis", "value": "proxmox: in config.yaml aktivieren"}]))

    async def fetch_web_icons() -> None:
        """Web apps without a picture yet (e.g. added before this version) get theirs in the background."""
        for app_id, app in list(apps.apps.items()):
            if app.get("kind") == "web" and not icons.path_for(app_id, []):
                await asyncio.to_thread(icons.fetch_web, app_id, app["url"])

    async def loop() -> None:
        while True:
            try:
                refresh_apps()
                custom_hints()
            except Exception:
                log.exception("app status failed")
            for tid in store.tile_ids:
                try:
                    data = sources.get(tid)
                    if data:
                        store.update(tid, data)
                except Exception:  # one broken source must never kill the hub
                    log.exception("source %s failed", tid)
            await broadcast()
            await asyncio.sleep(cfg["refresh_seconds"])

    async def pve_loop() -> None:
        assert pve is not None
        while True:
            try:
                tiles = await asyncio.to_thread(pve.fetch)
                for tid, payload in tiles.items():
                    if tid in store.defs:
                        store.update(tid, payload)
                for d in store.custom_of("pve_guest"):
                    store.update(d["id"], {**guest_tile(pve.resources, d["vmid"]), "ttl": pve.ttl})
                if pve_state["ok"] is False:
                    log.info("Proxmox wieder erreichbar")
                pve_state.update(ok=True, error="")
            except ProxmoxError as exc:
                if pve_state["error"] != str(exc):  # log a problem once, not every 10 seconds
                    log.error("Proxmox: %s", exc)
                pve_state.update(ok=False, error=str(exc))
            except Exception:
                log.exception("Proxmox poll failed")
                pve_state.update(ok=False, error="Unerwarteter Fehler (siehe Log)")
            await asyncio.sleep(pve.interval)

    async def ha_loop() -> None:
        assert ha is not None
        while True:
            for d in store.custom_of("ha"):
                try:
                    store.update(d["id"], await asyncio.to_thread(ha.get, d))
                    if ha_state["ok"] is False:
                        log.info("Home Assistant wieder erreichbar")
                    ha_state.update(ok=True, error="")
                except HAError as exc:
                    if ha_state["error"] != str(exc):
                        log.error("Home Assistant: %s", exc)
                    ha_state.update(ok=False, error=str(exc))
                except Exception:
                    log.exception("Home Assistant poll failed")
                    ha_state.update(ok=False, error="Unerwarteter Fehler (siehe Log)")
            await asyncio.sleep(ha.interval)

    async def check_updates() -> None:
        update_state.update(await asyncio.to_thread(upd.check, cfg, fetch))
        if update_state["error"]:
            log.warning("Update-Prüfung: %s", update_state["error"])
        await broadcast()

    async def update_loop() -> None:
        await asyncio.sleep(60)  # let the hub settle after boot, then check every 6 hours
        while True:
            try:
                await check_updates()
            except Exception:
                log.exception("update check failed")
            await asyncio.sleep(6 * 3600)

    async def stop_apps() -> list:
        stopped = await asyncio.to_thread(apps.stop)
        refresh_apps()
        await broadcast()
        return stopped

    async def apply_display(on: bool) -> None:
        await asyncio.to_thread(display.set, on)  # runs wlr-randr, keep it off the event loop
        await broadcast()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        nonlocal bridge
        running_loop = asyncio.get_running_loop()
        tasks = [asyncio.create_task(loop())]
        if not mock:
            tasks.append(asyncio.create_task(fetch_web_icons()))
        touch = TouchExit(lambda: apps.any_running() is not None,
                          lambda: asyncio.run_coroutine_threadsafe(stop_apps(), running_loop), hold_seconds=3.0)
        touch.start()  # hold a corner of the touch display for 3 s to close the running app
        if pve is not None:
            tasks.append(asyncio.create_task(pve_loop()))
        if ha is not None:
            tasks.append(asyncio.create_task(ha_loop()))
        if update_state["enabled"]:
            tasks.append(asyncio.create_task(update_loop()))
        if mqtt_state["enabled"]:
            if not mqtt_conf.get("host"):
                mqtt_state["error"] = "mqtt.host fehlt in config.yaml"
                log.error("mqtt.enabled is true but %s", mqtt_state["error"])
            else:
                try:
                    bridge = MqttBridge(
                        mqtt_conf, __version__,
                        on_command=lambda on: asyncio.run_coroutine_threadsafe(apply_display(on), running_loop),
                        on_stop_apps=lambda: asyncio.run_coroutine_threadsafe(stop_apps(), running_loop),
                        client_factory=mqtt_factory)
                    display.subscribe(bridge.publish_display)
                    bridge.start()
                except Exception as exc:  # e.g. paho-mqtt missing: the hub must keep running
                    mqtt_state["error"] = f"MQTT konnte nicht starten: {exc}"
                    log.error(mqtt_state["error"])
        yield
        touch.stop()
        apps.stop()  # an app started from the hub must not outlive it
        for t in tasks:
            t.cancel()
        if pve is not None:
            pve.close()
        if ha is not None:
            ha.close()
        if bridge is not None:
            bridge.stop()

    app = FastAPI(title="Denn's Hub", version=__version__, lifespan=lifespan)

    @app.middleware("http")
    async def revalidate_ui(request: Request, call_next):
        """The display's browser must ask for newer files after every update instead of using its disk cache."""
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    def auth(authorization: str = Header(default="")) -> None:
        token = cfg["auth"]["token"]
        if not token:
            raise HTTPException(503, "Ingest disabled: set auth.token in config.yaml")
        if not hmac.compare_digest(authorization, f"Bearer {token}"):
            raise HTTPException(401, "Invalid token")

    def local_or_token(request: Request, authorization: str = Header(default="")) -> None:
        """Changes from the touch display itself (loopback) need no token; from the network the token is required."""
        host = request.client.host if request.client else ""
        if host in ("127.0.0.1", "::1"):
            # a web page opened on the Pi itself (e.g. a web app) must not be able to drive the hub: browsers always send
            # Origin on cross-site requests, so anything not from the hub's own page is refused
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc != request.headers.get("host", ""):
                raise HTTPException(403, "Anfrage von einer fremden Seite abgelehnt")
            return
        token = cfg["auth"]["token"]
        if token and hmac.compare_digest(authorization, f"Bearer {token}"):
            return
        raise HTTPException(403, "Nur direkt am Display oder mit Token erlaubt")

    @app.post("/api/layout", dependencies=[Depends(local_or_token)])
    async def set_layout(body: LayoutBody):
        try:
            store.set_layout(body.page, body.order)
        except KeyError:
            raise HTTPException(404, f"Unknown page {body.page}")
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except OSError as exc:
            log.error("Could not save layout: %s", exc)
            raise HTTPException(500, "Anordnung konnte nicht gespeichert werden")
        await broadcast()
        return {"ok": True}

    # ---------- editor (Windows companion): tile settings, custom tiles, restart ----------

    @app.get("/api/config/tiles", dependencies=[Depends(auth)])
    def get_tile_config():
        view = store.editor_view()
        for page in view["pages"]:
            for t in page["tiles"]:
                if t.get("action") == "launch":  # an app: the editor can set its picture (and a web app's address)
                    app_id = store.defs[t["id"]].get("app", "")
                    a = apps.apps.get(app_id, {})
                    t["app_id"], t["app_kind"], t["url"] = app_id, a.get("kind"), a.get("url", "")
                    t["icon_url"] = icons.custom_url(app_id)
        return {**view, "version": __version__,
                "sources": {"proxmox": pve is not None, "homeassistant": ha is not None}}

    @app.put("/api/config/tiles/{tile_id}", dependencies=[Depends(auth)])
    async def put_tile_config(tile_id: str, body: TileChangeBody):
        changes = body.model_dump(exclude_unset=True)  # a value sent as null resets it to the default
        try:
            store.configure(tile_id, changes)
        except KeyError:
            raise HTTPException(404, f"Unknown tile {tile_id}")
        except TileError as exc:
            raise HTTPException(422, str(exc))
        except OSError as exc:
            log.error("Could not save tiles: %s", exc)
            raise HTTPException(500, "Einstellung konnte nicht gespeichert werden")
        await broadcast()
        return {"ok": True}

    @app.post("/api/config/tiles", dependencies=[Depends(auth)])
    async def post_custom_tile(spec: dict):
        try:
            tile = store.add_tile(spec)
        except TileError as exc:
            raise HTTPException(422, str(exc))
        except OSError as exc:
            log.error("Could not save tiles: %s", exc)
            raise HTTPException(500, "Kachel konnte nicht gespeichert werden")
        await broadcast()
        return JSONResponse({"id": tile["id"]}, status_code=201)

    @app.delete("/api/config/tiles/{tile_id}", dependencies=[Depends(auth)])
    async def delete_custom_tile(tile_id: str):
        try:
            if store.defs.get(tile_id, {}).get("kind") == "app":  # an installed app: remove its files too
                await remove_installed_app(store.defs[tile_id]["app"])
                return {"ok": True}
            store.remove_tile(tile_id)
        except KeyError:
            raise HTTPException(404, f"Unknown tile {tile_id}")
        except TileError as exc:
            raise HTTPException(409, str(exc))
        except OSError as exc:
            log.error("Could not save tiles: %s", exc)
            raise HTTPException(500, "Kachel konnte nicht entfernt werden")
        await broadcast()
        return {"ok": True}

    @app.post("/api/system/{action}", dependencies=[Depends(auth)])
    def post_system(action: str):
        """Asks the root helper (systemd path unit) to restart the hub or reboot/power off the Pi."""
        if action not in SYSTEM_ACTIONS:
            raise HTTPException(404, "Unbekannte Aktion")
        try:
            request = Path(cfg["data_dir"]) / "system.request"
            request.parent.mkdir(parents=True, exist_ok=True)
            request.write_text(action)
        except OSError as exc:
            raise HTTPException(500, f"Anforderung konnte nicht gespeichert werden: {exc}")
        log.warning("System-Aktion angefordert: %s", action)
        return JSONResponse({"accepted": True, "action": action}, status_code=202)

    @app.get("/api/update")
    def get_update():
        return {**update_state, "status": upd.read_status(Path(cfg["data_dir"]))}

    @app.post("/api/update/check", dependencies=[Depends(local_or_token)])
    async def post_update_check():
        await check_updates()
        return update_state

    @app.post("/api/update/apply", dependencies=[Depends(local_or_token)])
    async def post_update_apply():
        """Asks the root updater (systemd path unit) to install the update; the hub itself never runs as root."""
        if not update_state["available"]:
            raise HTTPException(409, "Kein Update verfügbar")
        try:
            request = Path(cfg["data_dir"]) / "update.request"
            request.parent.mkdir(parents=True, exist_ok=True)
            request.write_text(str(time.time()))
        except OSError as exc:
            raise HTTPException(500, f"Anforderung konnte nicht gespeichert werden: {exc}")
        return JSONResponse({"accepted": True, "version": update_state["latest"]}, status_code=202)

    @app.get("/api/apps")
    def get_apps():
        return [{"id": a, "title": apps.apps[a].get("title", a), "running": apps.running(a),
                 "installed": apps.is_installed(a)} for a in apps.apps]

    # ---------- install apps from a URL (editor, token only) ----------

    async def remove_installed_app(app_id: str) -> None:
        try:
            rec = await asyncio.to_thread(apps.unregister, app_id)
        except AppError as exc:
            raise HTTPException(exc.code, str(exc))
        await asyncio.to_thread(installer.remove_files, rec)
        icons.remove(app_id)
        tid = app_tile_id(app_id)
        if tid in store.defs:
            store.remove_tile(tid)
        await broadcast()

    async def run_install(rec: dict, url: str, sha256: str | None, entry: str | None, icon_url: str = "") -> None:
        try:
            extra = await asyncio.to_thread(installer.install_binary, rec["id"], url, sha256, entry)
            rec.update(extra)
            apps.register(rec)
            store.add_app_tile(rec["id"], rec["title"], rec["icon"], rec["colors"])
            if icon_url:
                try:
                    await asyncio.to_thread(icons.set_custom, rec["id"], icon_url)
                except inst.InstallError as exc:
                    log.warning("Bild fuer %s: %s", rec["id"], exc)
            refresh_apps()
            await broadcast()
            installer.finish(rec["id"])
            log.info("App %s installiert", rec["id"])
        except inst.InstallError as exc:
            installer.fail(str(exc))
        except (AppError, TileError) as exc:
            await asyncio.to_thread(installer.remove_files, rec)
            apps.records = [r for r in apps.records if r["id"] != rec["id"]]
            apps.apps.pop(rec["id"], None)
            installer.fail(str(exc))
        except Exception:
            log.exception("App-Installation fehlgeschlagen")
            installer.fail("Unerwarteter Fehler (siehe Log)")

    @app.post("/api/apps/install", dependencies=[Depends(auth)])
    async def post_app_install(body: InstallBody):
        try:
            title = body.title.strip()
            if not 1 <= len(title) <= 40:
                raise inst.InstallError("Titel: 1 bis 40 Zeichen")
            if body.kind not in ("web", "binary"):
                raise inst.InstallError("Unbekannte Art")
            url = inst.validate_url(body.url)
            sha = inst.validate_sha256(body.sha256)
            icon_url = (body.icon_url or "").strip()
            if icon_url:
                inst.validate_url(icon_url)
            app_id = inst.make_app_id(title, set(apps.apps) | {t[4:] for t in store.defs if t.startswith("app_")})
            rec = {"id": app_id, "title": title, "kind": body.kind, "icon": "apps", "colors": ["#22d3ee", "#8b5cf6"]}
            if body.kind == "web":
                rec["url"] = url
                apps.register(rec)
                try:
                    store.add_app_tile(app_id, title)
                except TileError as exc:
                    apps.unregister(app_id)
                    raise inst.InstallError(str(exc))
                if icon_url:
                    try:
                        await asyncio.to_thread(icons.set_custom, app_id, icon_url)
                    except inst.InstallError as exc:
                        log.warning("Bild fuer %s: %s", app_id, exc)
                await asyncio.to_thread(icons.fetch_web, app_id, url)
                refresh_apps()
                await broadcast()
                return JSONResponse({"id": app_id, "state": "done"}, status_code=201)
            installer.begin("Starte …")
        except inst.InstallError as exc:
            raise HTTPException(409 if installer.busy else 422, str(exc))
        except AppError as exc:
            raise HTTPException(exc.code, str(exc))
        task = asyncio.create_task(run_install(rec, url, sha, (body.entry or "").strip() or None, icon_url))
        bg_tasks.add(task)
        task.add_done_callback(bg_tasks.discard)
        return JSONResponse({"id": app_id, "state": "running"}, status_code=202)

    async def run_release_install(app_id: str, src: dict) -> None:
        try:
            tag = await asyncio.to_thread(installer.install_from_release, app_id, src.get("github", ""), src.get("asset", ""), src.get("entry"))
            installer.finish(app_id, f"Installiert ({tag})")
            log.info("App %s aus Release %s installiert", app_id, tag)
        except inst.InstallError as exc:
            installer.fail(str(exc))
        except Exception:
            log.exception("App-Installation aus Release fehlgeschlagen")
            installer.fail("Unerwarteter Fehler (siehe Log)")
        finally:
            refresh_apps()  # after the status changed, so the tile leaves "Aktualisiere ..."
            await broadcast()

    @app.post("/api/apps/{app_id}/install", dependencies=[Depends(auth)])
    async def post_app_release_install(app_id: str):
        """Installs/updates an app of config.yaml that has an "install" source (GitHub release), e.g. Denn's IPTV."""
        entry = apps.apps.get(app_id)
        src = entry.get("install") if entry else None
        if not isinstance(src, dict):
            raise HTTPException(404, "Fuer diese App gibt es keine Installation")
        if apps.running(app_id):
            raise HTTPException(409, "Die App laeuft - bitte erst beenden")
        try:
            installer.begin("Starte …", app_id)
        except inst.InstallError as exc:
            raise HTTPException(409, str(exc))
        task = asyncio.create_task(run_release_install(app_id, src))
        bg_tasks.add(task)
        task.add_done_callback(bg_tasks.discard)
        return JSONResponse({"id": app_id, "state": "running"}, status_code=202)

    async def run_update_restart(app_id: str, src: dict, was_running: bool) -> None:
        await asyncio.sleep(1.5)  # let the answer reach the app that asked before it is closed
        try:
            if was_running:
                await asyncio.to_thread(apps.stop, app_id)
                refresh_apps()
                await broadcast()
            tag = await asyncio.to_thread(installer.install_from_release, app_id, src.get("github", ""), src.get("asset", ""), src.get("entry"))
            installer.finish(app_id, f"Installiert ({tag})")
            log.info("App %s auf %s aktualisiert", app_id, tag)
        except inst.InstallError as exc:
            installer.fail(str(exc))
        except Exception:
            log.exception("App-Aktualisierung fehlgeschlagen")
            installer.fail("Unerwarteter Fehler (siehe Log)")
        finally:
            if was_running:  # the app comes back, with the new version (or the old one when the update failed)
                try:
                    await asyncio.to_thread(apps.launch, app_id)
                except AppError as exc:
                    log.error("App %s konnte nicht neu gestartet werden: %s", app_id, exc)
            refresh_apps()
            await broadcast()

    @app.post("/api/apps/{app_id}/update", dependencies=[Depends(local_or_token)])
    async def post_app_update(app_id: str):
        """For the app itself ("Update available - update now" inside Denn's IPTV): installs the newest release, then
        restarts the app. Like starting an app, this is allowed from the display itself without a token."""
        entry = apps.apps.get(app_id)
        src = entry.get("install") if entry else None
        if not isinstance(src, dict):
            raise HTTPException(404, "Fuer diese App gibt es keine Aktualisierung")
        was_running = apps.running(app_id)
        try:
            installer.begin("Aktualisiere …", app_id)
        except inst.InstallError as exc:
            raise HTTPException(409, str(exc))
        task = asyncio.create_task(run_update_restart(app_id, src, was_running))
        bg_tasks.add(task)
        task.add_done_callback(bg_tasks.discard)
        return JSONResponse({"id": app_id, "state": "running", "restart": was_running}, status_code=202)

    @app.get("/api/apps/install/status")
    def get_install_status():
        return installer.status

    @app.put("/api/apps/{app_id}", dependencies=[Depends(auth)])
    async def put_app(app_id: str, body: AppChangeBody):
        """Changes the picture of any app, and the address of an installed web app (used from the next start)."""
        rec = next((r for r in apps.records if r["id"] == app_id), None)
        url = None
        try:
            if body.url is not None:
                if rec is None or rec.get("kind") != "web":
                    raise HTTPException(409, "Nur die Adresse einer installierten Web-App laesst sich aendern")
                url = inst.validate_url(body.url)
            if body.icon_url is not None:
                if app_id not in apps.apps:
                    raise HTTPException(404, f"Unbekannte App: {app_id}")
                await asyncio.to_thread(icons.set_custom, app_id, body.icon_url)
            if url:
                apps.register({**rec, "url": url})
                await asyncio.to_thread(icons.fetch_web, app_id, url)
        except inst.InstallError as exc:
            raise HTTPException(422, str(exc))
        except AppError as exc:
            raise HTTPException(exc.code, str(exc))
        refresh_apps()
        await broadcast()
        return {"ok": True, "url": url}

    @app.get("/api/apps/{app_id}/icon")
    def get_app_icon(app_id: str):
        path = icons.path_for(app_id, apps.program_dirs(app_id)) if app_id in apps.apps else None
        if not path:
            raise HTTPException(404, "Kein Bild")
        # an SVG must never run as a page of the hub
        return FileResponse(path, media_type=ICON_TYPES[path.suffix[1:].lower()],
                            headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
                                     "X-Content-Type-Options": "nosniff"})

    @app.delete("/api/apps/{app_id}", dependencies=[Depends(auth)])
    async def delete_app(app_id: str):
        await remove_installed_app(app_id)
        return {"ok": True}

    @app.post("/api/apps/stop", dependencies=[Depends(local_or_token)])
    async def post_apps_stop():
        return {"stopped": await stop_apps()}

    @app.post("/api/apps/{app_id}/launch", dependencies=[Depends(local_or_token)])
    async def post_app_launch(app_id: str):
        try:
            await asyncio.to_thread(apps.launch, app_id)
        except AppError as exc:
            raise HTTPException(exc.code, str(exc))
        refresh_apps()
        await broadcast()
        return JSONResponse({"started": app_id}, status_code=202)

    @app.get("/api/display")
    def get_display():
        return {"on": display.on, "mode": display.mode, "error": display.error}

    @app.post("/api/display", dependencies=[Depends(local_or_token)])
    async def set_display(body: DisplayBody):
        await apply_display(body.on)
        return {"on": display.on}

    @app.get("/api/tiles")
    def tiles():
        return store.snapshot()

    @app.get("/api/health")
    def health():
        out = {"ok": True, "version": __version__, "mode": cfg["mode"],
               "display": {"on": display.on, "mode": display.mode, "error": display.error}}
        if update_state["enabled"]:
            out["update"] = {"available": update_state["available"], "latest": update_state["latest"],
                             "error": update_state["error"]}
        if mqtt_state["enabled"]:
            out["mqtt"] = {"connected": bool(bridge and bridge.connected),
                           "error": mqtt_state["error"] or (bridge.error if bridge else "")}
        if pve_state["enabled"]:
            out["proxmox"] = {"ok": pve_state["ok"], "error": pve_state["error"]}
        if ha_state["enabled"]:
            out["homeassistant"] = {"ok": ha_state["ok"], "error": ha_state["error"]}
        return out

    @app.post("/api/ingest/{tile_id}", dependencies=[Depends(auth)])
    def ingest(tile_id: str, payload: dict):
        try:
            store.update(tile_id, payload)
        except KeyError:
            raise HTTPException(404, f"Unknown tile {tile_id}")
        return {"ok": True}

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        clients.add(sock)
        try:
            await sock.send_json(full_snapshot())
            while True:
                await sock.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            clients.discard(sock)

    @app.get("/")
    def index():
        return FileResponse(WEB_DIR / "index.html")

    app.mount("/", StaticFiles(directory=WEB_DIR), name="web")
    return app


def main() -> None:
    ap = argparse.ArgumentParser(prog="dennshub", description="Denn's Hub firmware")
    ap.add_argument("-c", "--config", default="config.yaml")
    ap.add_argument("--mock", action="store_true", help="force mock data")
    ap.add_argument("--port", type=int)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config(args.config)
    if args.mock:
        cfg["mode"] = "mock"
    if args.port:
        cfg["port"] = args.port
    uvicorn.run(create_app(cfg), host=cfg["host"], port=cfg["port"], log_level="info")


if __name__ == "__main__":
    main()
