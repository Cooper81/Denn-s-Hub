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

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from . import updater as upd
from .apps import AppError, AppManager, tile_id as app_tile_id
from .config import load_config
from .display import DisplayController
from .mqtt_bridge import MqttBridge
from .proxmox import ProxmoxError, ProxmoxSource
from .sources import MockSources, PiSources
from .store import TileStore

log = logging.getLogger("dennshub")
WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class LayoutBody(BaseModel):
    page: str
    order: list[str]


class DisplayBody(BaseModel):
    on: bool


def create_app(cfg: dict, pve_transport=None, mqtt_factory=None, display_runner=None, update_fetch=None,
               app_popen=None) -> FastAPI:
    store = TileStore(cfg)
    apps = AppManager(cfg, popen=app_popen) if app_popen else AppManager(cfg)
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
                store.update(app_tile_id(app_id), apps.payload(app_id))

    async def loop() -> None:
        while True:
            try:
                refresh_apps()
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
        if pve is not None:
            tasks.append(asyncio.create_task(pve_loop()))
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
        apps.stop()  # an app started from the hub must not outlive it
        for t in tasks:
            t.cancel()
        if pve is not None:
            pve.close()
        if bridge is not None:
            bridge.stop()

    app = FastAPI(title="Denn's Hub", version=__version__, lifespan=lifespan)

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
        return [{"id": a, "title": apps.apps[a].get("title", a), "running": apps.running(a)} for a in apps.apps]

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
