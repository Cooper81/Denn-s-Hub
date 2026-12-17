# Copyright (c) 2026 Cooper81 - MIT License
"""In-memory tile state with history, thresholds, pages and a persistent tile order."""
from __future__ import annotations

import json
import logging
import os
import time
from collections import deque
from pathlib import Path

log = logging.getLogger("dennshub.store")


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
        self.defs = {t["id"]: t for p in pages for t in p["tiles"]}
        self.page_of = {t["id"]: p["id"] for p in pages for t in p["tiles"]}
        self.tile_ids = list(self.defs)
        self.data: dict[str, dict] = {}
        self.hist: dict[str, deque] = {tid: deque(maxlen=n) for tid in self.tile_ids}
        self._layout_file = Path(cfg.get("data_dir", "./data")) / "layout.json"
        self._load_layout()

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
        if sorted(order) != sorted(page["tiles"]):
            raise ValueError("order must contain exactly the tiles of the page")
        page["tiles"] = list(order)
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
        d = self.defs[tid]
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
            d, cur = self.defs[tid], self.data.get(tid)
            on = self._online(cur, now)
            online[tid] = on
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
                "details": cur.get("details", []) if cur else [],
                "history": list(self.hist[tid]),
                "updated": cur["updated"] if cur else None,
            })
        # the Windows companion counts as online when any tile it feeds is online
        companion = any(
            online[t] for p in self.pages if p["requires"] == "pc" for t in p["tiles"]
            if self.defs[t].get("source", "pc") == "pc"
        )
        return {"ts": now, "tiles": tiles, "pages": [dict(p) for p in self.pages], "companion_online": companion}
