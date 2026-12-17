# Copyright (c) 2026 Cooper81 - MIT License
"""Display on/off. Always blanks the UI; in "power" mode it also switches the HDMI output off with wlr-randr
(works inside the cage/wlroots kiosk session). The panel's backlight itself cannot be controlled by software."""
from __future__ import annotations

import logging
import os
import subprocess
from typing import Callable

log = logging.getLogger("dennshub.display")


def _run(cmd: list[str]) -> str:
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")  # the kiosk session of the same user
    env.setdefault("WAYLAND_DISPLAY", "wayland-0")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=8, env=env)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip() or f"exit {r.returncode}")
    return r.stdout


def parse_output_name(wlr_randr_output: str) -> str | None:
    """wlr-randr lists each output as an unindented line: 'HDMI-A-1 "Vendor Model (HDMI-A-1)"'."""
    for line in wlr_randr_output.splitlines():
        if line and not line[0].isspace():
            return line.split()[0]
    return None


class DisplayController:
    def __init__(self, cfg: dict, runner: Callable[[list[str]], str] | None = None):
        screen = cfg.get("screen", {})
        self.mode = screen.get("off_mode", "power")  # power | blank
        self.output = screen.get("output", "") or ""
        self.on = True
        self.error = ""
        self._run = runner or _run
        self._power = cfg.get("mode") == "real" and self.mode == "power"
        self._listeners: list[Callable[[bool], None]] = []

    def subscribe(self, callback: Callable[[bool], None]) -> None:
        self._listeners.append(callback)

    def set(self, on: bool) -> bool:
        """Returns True when the state changed. Blocking (runs wlr-randr): call it in a thread from async code."""
        changed = on != self.on
        self.on = on
        if self._power:
            self._apply_power(on)
        if changed:
            for cb in self._listeners:
                try:
                    cb(on)
                except Exception:
                    log.exception("display listener failed")
        return changed

    def _apply_power(self, on: bool) -> None:
        try:
            output = self.output or parse_output_name(self._run(["wlr-randr"]))
            if not output:
                raise RuntimeError("kein Ausgang gefunden")
            self._run(["wlr-randr", "--output", output, "--on" if on else "--off"])
            self.error = ""
        except Exception as exc:  # the UI is blanked anyway, so a failure here is not fatal
            msg = f"HDMI schalten fehlgeschlagen: {exc}"
            if msg != self.error:
                log.error(msg)
            self.error = msg
