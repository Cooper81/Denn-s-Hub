# Copyright (c) 2026 Cooper81 - MIT License
"""Home Assistant source for custom "ha" tiles: reads entity states over the REST API (long-lived access token)."""
from __future__ import annotations

import logging

import httpx

log = logging.getLogger("dennshub.ha")


class HAError(Exception):
    """Problem with a short, user-readable message."""


def tile_payload(state: dict, spec: dict) -> dict:
    """Pure function: HA state object -> tile payload. spec may hold min/max for the percent bar."""
    attrs = state.get("attributes") or {}
    raw = str(state.get("state", ""))
    unit = str(attrs.get("unit_of_measurement") or "")
    name = str(attrs.get("friendly_name") or spec.get("entity", ""))
    details = [{"label": "Name", "value": name}, {"label": "Entity", "value": str(spec.get("entity", ""))},
               {"label": "Zustand", "value": f"{raw} {unit}".strip()}]
    if raw in ("unavailable", "unknown"):
        return dict(value=0, unit="", percent=None, text="–", sub=name, level="warn", details=details)
    try:
        val = float(raw)
    except ValueError:
        return dict(value=0, unit="", percent=None, text=raw[:18], sub=name, details=details)
    percent = None
    if "min" in spec and "max" in spec:
        percent = max(0.0, min(100.0, (val - spec["min"]) / (spec["max"] - spec["min"]) * 100))
    shown = f"{val:g}"
    return dict(value=val, unit=unit, percent=percent, text=f"{shown} {unit}".strip(), sub=name, details=details)


class HASource:
    def __init__(self, conf: dict, transport: httpx.BaseTransport | None = None):
        self.base = conf["url"].rstrip("/") + "/api"
        self.interval = max(5, int(conf.get("interval_seconds", 15)))
        self.ttl = max(30, self.interval * 3)
        self._client = httpx.Client(headers={"Authorization": f"Bearer {conf['token']}"}, timeout=8.0,
                                    verify=bool(conf.get("verify_tls", True)), transport=transport)

    def close(self) -> None:
        self._client.close()

    def get(self, spec: dict) -> dict:
        try:
            r = self._client.get(f"{self.base}/states/{spec['entity']}")
        except httpx.ConnectError:
            raise HAError("Home Assistant nicht erreichbar (Adresse/Netzwerk pruefen)")
        except httpx.TimeoutException:
            raise HAError("Home Assistant antwortet nicht (Zeitueberschreitung)")
        except httpx.HTTPError as exc:
            raise HAError(f"Verbindungsfehler: {type(exc).__name__}")
        if r.status_code == 401:
            raise HAError("Token abgelehnt (401): Long-Lived Access Token pruefen")
        if r.status_code == 404:
            return dict(value=0, unit="", percent=None, text="?", sub="Entity nicht gefunden", level="warn",
                        details=[{"label": "Entity", "value": spec["entity"]}, {"label": "Hinweis", "value": "In Home Assistant nicht vorhanden"}], ttl=self.ttl)
        if r.status_code >= 400:
            raise HAError(f"Home Assistant meldet {r.status_code}")
        out = tile_payload(r.json(), spec)
        out["ttl"] = self.ttl
        return out
