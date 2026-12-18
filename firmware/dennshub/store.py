# Copyright (c) 2026 Cooper81 - MIT License
"""In-memory tile state with history, thresholds, pages and a persistent tile order."""
from __future__ import annotations

import json
import logging
import os
import re
import time
from collections import deque
from pathlib import Path

log = logging.getLogger("dennshub.store")

HEX = re.compile(r"#[0-9a-fA-F]{6}")
CUSTOM_KINDS = ("pve_guest", "ha", "pc_value")  # tiles a user can add from the editor (source: pve | ha | pc)
KIND_SOURCE = {"pve_guest": "pve", "ha": "ha", "pc_value": "pc"}
KIND_ICON = {"pve_guest": "guests", "ha": "sparkle", "pc_value": "board"}


class TileError(ValueError):
    """Invalid tile configuration (message is shown to the user)."""


class TileStore:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        n = cfg["history_length"]
        pages = cfg["pages"]
        self.pages = [
            {"id": p["id"], "title": p.get("title", p["id"]), "requires": p.get("requires"),
             "tiles": [t["id"] for t in p["tiles"]]}
            for p in pages
        ]
        self.defs = {t["id"]: dict(t) for p in pages for t in p["tiles"]}
        self.page_of = {t["id"]: p["id"] for p in pages for t in p["tiles"]}
        self.tile_ids = list(self.defs)
        self.data: dict[str, dict] = {}
        self.hist: dict[str, deque] = {tid: deque(maxlen=n) for tid in self.tile_ids}
        self._layout_file = Path(cfg.get("data_dir", "./data")) / "layout.json"
        self._tiles_file = Path(cfg.get("data_dir", "./data")) / "tiles.json"
        self.overrides: dict[str, dict] = {}  # tile id -> {title, colors, warn, crit, hidden, icon}
        self.custom: dict[str, dict] = {}     # tiles added from the editor
        self._load_tiles()
        self._load_layout()

    # ---------- editor: overrides, hidden and custom tiles (persistent) ----------

    def _load_tiles(self) -> None:
        try:
            saved = json.loads(self._tiles_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception as exc:
            log.error("Ignoring broken %s (%s)", self._tiles_file, exc)
            return
        for spec in saved.get("custom", []):
            try:
                clean = self._clean_app(spec) if spec.get("kind") == "app" else self._clean_custom(spec, spec.get("id"))
                self._insert_custom(clean, save=False)
            except (TileError, KeyError, AttributeError, TypeError) as exc:
                log.error("Ignoring custom tile %r (%s)", spec, exc)
        for tid, ov in (saved.get("overrides") or {}).items():
            if tid in self.defs and isinstance(ov, dict):
                try:
                    self.overrides[tid] = self._clean_changes(ov)
                except TileError as exc:
                    log.error("Ignoring settings of %s (%s)", tid, exc)

    def _save_tiles(self) -> None:
        self._tiles_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._tiles_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"overrides": self.overrides, "custom": list(self.custom.values())},
                                  indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._tiles_file)

    def eff(self, tid: str) -> dict:
        """Tile definition with the user's changes applied."""
        return {**self.defs[tid], **self.overrides.get(tid, {})}

    def hidden(self, tid: str) -> bool:
        return bool(self.overrides.get(tid, {}).get("hidden"))

    @staticmethod
    def _clean_changes(ch: dict) -> dict:
        out: dict = {}
        if "title" in ch:
            title = str(ch["title"]).strip()
            if not 1 <= len(title) <= 40:
                raise TileError("Titel: 1 bis 40 Zeichen")
            out["title"] = title
        if "colors" in ch:
            cols = ch["colors"]
            if not (isinstance(cols, list) and len(cols) == 2 and all(isinstance(c, str) and HEX.fullmatch(c) for c in cols)):
                raise TileError("Farben: zwei Werte im Format #rrggbb")
            out["colors"] = [c.lower() for c in cols]
        for key in ("warn", "crit"):
            if key in ch and ch[key] is not None:
                try:
                    v = float(ch[key])
                except (TypeError, ValueError):
                    raise TileError(f"{key}: Zahl erwartet")
                if not 0 <= v <= 1000:
                    raise TileError(f"{key}: 0 bis 1000")
                out[key] = v
        if "icon" in ch and ch["icon"] is not None:
            if not re.fullmatch(r"[a-z]{2,12}", str(ch["icon"])):
                raise TileError("Symbol ungueltig")
            out["icon"] = str(ch["icon"])
        if "hidden" in ch:
            out["hidden"] = bool(ch["hidden"])
        return out

    def configure(self, tid: str, changes: dict) -> None:
        """Merges changes into the overrides of a tile. A value of null resets warn/crit/title/colors/icon."""
        if tid not in self.defs:
            raise KeyError(tid)
        reset = {k for k, v in changes.items() if v is None}
        new = self._clean_changes({k: v for k, v in changes.items() if v is not None})
        cur = {k: v for k, v in self.overrides.get(tid, {}).items() if k not in reset}
        cur.update(new)
        if cur:
            self.overrides[tid] = cur
        else:
            self.overrides.pop(tid, None)
        self._save_tiles()

    def _clean_custom(self, spec: dict, tid: str | None) -> dict:
        kind = spec.get("kind")
        if kind not in CUSTOM_KINDS:
            raise TileError("Unbekannte Kachel-Art")
        page = spec.get("page")
        if not any(p["id"] == page for p in self.pages):
            raise TileError("Unbekannte Seite")
        base = self._clean_changes({k: spec[k] for k in ("title", "colors", "icon", "warn", "crit") if spec.get(k) is not None})
        if "title" not in base:
            raise TileError("Titel fehlt")
        out = {"id": tid, "page": page, "kind": kind, "source": KIND_SOURCE[kind], "title": base["title"],
               "icon": base.get("icon", KIND_ICON[kind]), "colors": base.get("colors", ["#22d3ee", "#8b5cf6"]),
               "warn": base.get("warn", 101), "crit": base.get("crit", 101)}
        if kind == "pve_guest":
            try:
                vmid = int(spec.get("vmid"))
            except (TypeError, ValueError):
                raise TileError("VMID: ganze Zahl erwartet")
            if not 100 <= vmid <= 999999999:
                raise TileError("VMID: mindestens 100")
            out["vmid"] = vmid
        elif kind == "ha":
            entity = str(spec.get("entity", "")).strip().lower()
            if not re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", entity):
                raise TileError("Entity-ID z. B. sensor.wohnzimmer_temperatur")
            out["entity"] = entity
            for key in ("min", "max"):  # optional scale: percent = (value - min) / (max - min)
                if spec.get(key) not in (None, ""):
                    try:
                        out[key] = float(spec[key])
                    except (TypeError, ValueError):
                        raise TileError(f"{key}: Zahl erwartet")
            if "min" in out and "max" in out and out["max"] <= out["min"]:
                raise TileError("max muss groesser als min sein")
        return out

    def _clean_app(self, spec: dict) -> dict:
        """Tile of an app installed from the editor (launches it like the apps from config.yaml)."""
        app_id = str(spec.get("app", ""))
        if not re.fullmatch(r"[a-z0-9-]{1,30}", app_id) or spec.get("id") != f"app_{app_id}":
            raise TileError("App-ID ungueltig")
        if not any(p["id"] == "apps" for p in self.pages):
            raise TileError("Die Seite „Apps“ fehlt in der Konfiguration")
        base = self._clean_changes({k: spec[k] for k in ("title", "colors", "icon") if spec.get(k) is not None})
        return {"id": spec["id"], "page": "apps", "kind": "app", "source": "app", "action": "launch", "app": app_id,
                "title": base.get("title", app_id), "icon": base.get("icon", "apps"),
                "colors": base.get("colors", ["#22d3ee", "#8b5cf6"]), "warn": 101, "crit": 101}

    def add_app_tile(self, app_id: str, title: str, icon: str = "apps", colors: list[str] | None = None) -> None:
        spec = {"id": f"app_{app_id}", "app": app_id, "title": title, "icon": icon}
        if colors:
            spec["colors"] = colors
        clean = self._clean_app(spec)
        if clean["id"] in self.defs:
            return  # reinstall of the same app keeps its tile
        self._insert_custom(clean)

    def _insert_custom(self, spec: dict, save: bool = True) -> None:
        tid = spec["id"]
        if tid in self.defs:
            raise TileError("Kachel-ID existiert schon")
        self.custom[tid] = spec
        self.defs[tid] = {k: v for k, v in spec.items() if k != "page"}
        self.page_of[tid] = spec["page"]
        self.tile_ids.append(tid)
        self.hist[tid] = deque(maxlen=self.cfg["history_length"])
        next(p for p in self.pages if p["id"] == spec["page"])["tiles"].append(tid)
        if save:
            self._save_tiles()

    def add_tile(self, spec: dict) -> dict:
        n = 1
        while f"c{n}" in self.defs:
            n += 1
        clean = self._clean_custom(spec, f"c{n}")
        self._insert_custom(clean)
        return clean

    def remove_tile(self, tid: str) -> None:
        if tid not in self.defs:
            raise KeyError(tid)
        if tid not in self.custom:
            raise TileError("Eingebaute Kacheln kann man nur ausblenden")
        page = self.page_of.pop(tid)
        next(p for p in self.pages if p["id"] == page)["tiles"].remove(tid)
        del self.custom[tid], self.defs[tid], self.hist[tid]
        self.tile_ids.remove(tid)
        self.overrides.pop(tid, None)
        self.data.pop(tid, None)
        self._save_tiles()
        self._save_layout()

    def custom_of(self, kind: str) -> list[dict]:
        return [d for d in self.custom.values() if d["kind"] == kind]

    def editor_view(self) -> dict:
        """Everything the editor needs: pages with all their tiles, hidden ones included."""
        pages = []
        for p in self.pages:
            tiles = []
            for tid in p["tiles"]:
                d, e = self.defs[tid], self.eff(tid)
                tiles.append({"id": tid, "title": e["title"], "default_title": d["title"], "icon": e.get("icon", "sparkle"),
                              "colors": e.get("colors", ["#22d3ee", "#8b5cf6"]), "warn": e.get("warn", 75),
                              "crit": e.get("crit", 90), "hidden": self.hidden(tid), "custom": tid in self.custom,
                              "kind": d.get("kind"), "action": d.get("action"),
                              "has_threshold": d.get("action") != "launch"})
            pages.append({"id": p["id"], "title": p["title"], "tiles": tiles})
        return {"pages": pages}

    # ---------- tile order (persistent) ----------

    def _load_layout(self) -> None:
        try:
            saved = json.loads(self._layout_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception as exc:
            log.error("Ignoring broken %s (%s)", self._layout_file, exc)
            return
        for page in self.pages:
            order = saved.get(page["id"])
            if isinstance(order, list):
                known = [i for i in order if i in page["tiles"]]
                page["tiles"] = known + [i for i in page["tiles"] if i not in known]

    def set_layout(self, page_id: str, order: list[str]) -> None:
        page = next((p for p in self.pages if p["id"] == page_id), None)
        if page is None:
            raise KeyError(page_id)
        visible = [t for t in page["tiles"] if not self.hidden(t)]
        if sorted(order) != sorted(visible):
            raise ValueError("order must contain exactly the tiles of the page")
        page["tiles"] = list(order) + [t for t in page["tiles"] if self.hidden(t)]
        self._save_layout()

    def _save_layout(self) -> None:
        self._layout_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._layout_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({p["id"]: p["tiles"] for p in self.pages}, indent=2), encoding="utf-8")
        os.replace(tmp, self._layout_file)

    # ---------- data ----------

    def update(self, tile_id: str, payload: dict) -> None:
        if tile_id not in self.defs:
            raise KeyError(tile_id)
        self.data[tile_id] = {**payload, "updated": time.time()}
        pct = payload.get("percent")
        if pct is not None:
            self.hist[tile_id].append(round(float(pct), 1))

    def _status(self, tid: str, cur: dict) -> str:
        level = cur.get("level")  # a source may force a status (e.g. failed backup)
        if level in ("ok", "warn", "crit"):
            return level
        percent = cur.get("percent")
        d = self.eff(tid)
        if percent is None:
            return "ok"
        if percent >= d.get("crit", 90):
            return "crit"
        if percent >= d.get("warn", 75):
            return "warn"
        return "ok"

    def _online(self, cur: dict | None, now: float) -> bool:
        if not cur:
            return False
        ttl = cur.get("ttl", self.cfg["offline_after_seconds"])  # slow sources (Proxmox) send their own ttl
        return now - cur["updated"] <= ttl

    def snapshot(self) -> dict:
        now = time.time()
        tiles = []
        online: dict[str, bool] = {}
        for tid in self.tile_ids:
            d, cur = self.eff(tid), self.data.get(tid)
            on = self._online(cur, now)
            online[tid] = on
            if self.hidden(tid):
                continue
            tiles.append({
                "id": tid, "page": self.page_of[tid], "title": d["title"], "icon": d.get("icon", "sparkle"),
                "colors": d.get("colors", ["#22d3ee", "#8b5cf6"]),
                "online": on,
                "status": self._status(tid, cur) if cur and on else "offline",
                "value": cur.get("value") if cur else None,
                "unit": cur.get("unit", "") if cur else "",
                "percent": cur.get("percent") if cur else None,
                "text": cur.get("text", "–") if cur else "–",
                "sub": cur.get("sub") if cur else None,
                "action": d.get("action"),  # "launch" = tapping starts an app instead of opening the detail view
                "installable": bool(cur and cur.get("installable")),
                "image": cur.get("image") if cur else None,  # picture of the app instead of the line symbol  # tapping asks "install now?"
                "details": cur.get("details", []) if cur else [],
                "history": list(self.hist[tid]),
                "updated": cur["updated"] if cur else None,
            })
        # the Windows companion counts as online when any tile it feeds is online
        companion = any(
            online[t] for p in self.pages if p["requires"] == "pc" for t in p["tiles"]
            if self.defs[t].get("source", "pc") == "pc"
        )
        return {"ts": now, "tiles": tiles, "pages": [{**p, "tiles": [t for t in p["tiles"] if not self.hidden(t)]} for p in self.pages],
                "companion_online": companion}
