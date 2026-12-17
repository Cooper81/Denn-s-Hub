# Copyright (c) 2026 Cooper81 - MIT License
"""Emergency exit for apps on the touch display: hold a finger in any corner of the screen for a few seconds.

Some apps (web pages, programs without their own close button) cover the whole display. This watches the touch
screen's input device directly (needs read access to /dev/input, the hub user is in the "input" group) and calls
`on_exit` when a finger stays in one corner long enough while an app is running. Any of the four corners works, so it
does not matter how the display is rotated.
"""
from __future__ import annotations

import logging
import os
import struct
import threading
import time

log = logging.getLogger("dennshub.touchexit")

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
ABS_X, ABS_Y, ABS_MT_X, ABS_MT_Y, ABS_MT_TRACKING_ID = 0x00, 0x01, 0x35, 0x36, 0x39
BTN_TOUCH = 0x14A
EVENT = struct.Struct("llHHi")  # struct input_event on 64-bit Linux (Raspberry Pi OS 64-bit)
EVENT32 = struct.Struct("iiHHi")  # 32-bit userland


class CornerHold:
    """Pure state machine: feed raw touch events, ask whether a corner has been held long enough."""

    def __init__(self, x_range: tuple[int, int], y_range: tuple[int, int], hold_seconds: float = 3.0, corner: float = 0.15):
        self.xr, self.yr = x_range, y_range
        self.hold, self.corner = hold_seconds, corner
        self.x = self.y = None
        self.touching = False
        self.since: float | None = None  # when the finger entered a corner (and stayed)

    def _norm(self, v: int, r: tuple[int, int]) -> float:
        lo, hi = r
        return 0.5 if hi <= lo else (v - lo) / (hi - lo)

    def _in_corner(self) -> bool:
        if self.x is None or self.y is None:
            return False
        nx, ny = self._norm(self.x, self.xr), self._norm(self.y, self.yr)
        return (nx <= self.corner or nx >= 1 - self.corner) and (ny <= self.corner or ny >= 1 - self.corner)

    def feed(self, etype: int, code: int, value: int, now: float) -> None:
        if etype == EV_ABS:
            if code in (ABS_X, ABS_MT_X):
                self.x = value
            elif code in (ABS_Y, ABS_MT_Y):
                self.y = value
            if code in (ABS_MT_X, ABS_MT_Y):
                self.touching = True  # multi-touch screens may never send BTN_TOUCH
            elif code == ABS_MT_TRACKING_ID:
                self.touching = value != -1  # -1 = finger lifted
                if not self.touching:
                    self.since = None
                    self.x = self.y = None
        elif etype == EV_KEY and code == BTN_TOUCH:
            self.touching = bool(value)
            if not value:
                self.since = None
                self.x = self.y = None
        elif etype == EV_SYN:
            if self.touching and self._in_corner():
                if self.since is None:
                    self.since = now
            else:
                self.since = None

    def held(self, now: float) -> bool:
        return self.since is not None and now - self.since >= self.hold

    def reset(self) -> None:
        self.since = None


def find_touch_devices(dev_dir: str = "/dev/input"):
    """Yields (path, x_range, y_range) for input devices that report absolute touch positions."""
    import fcntl  # Linux only

    def absinfo(fd: int, axis: int):
        buf = fcntl.ioctl(fd, 0x80184540 + axis, bytes(24))  # EVIOCGABS
        _value, lo, hi = struct.unpack("iii", buf[:12])
        return (lo, hi) if hi > lo else None

    try:
        names = sorted(n for n in os.listdir(dev_dir) if n.startswith("event"))
    except OSError:
        return
    for name in names:
        path = os.path.join(dev_dir, name)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            for ax, ay in ((ABS_MT_X, ABS_MT_Y), (ABS_X, ABS_Y)):
                try:
                    xr, yr = absinfo(fd, ax), absinfo(fd, ay)
                except OSError:
                    continue
                if xr and yr:
                    yield path, xr, yr
                    break
        finally:
            os.close(fd)


class TouchExit:
    """Background thread: while `active()` is true, a long corner touch calls `on_exit()` (once per touch)."""

    def __init__(self, active, on_exit, hold_seconds: float = 3.0, dev_dir: str = "/dev/input"):
        self.active, self.on_exit, self.hold, self.dev_dir = active, on_exit, hold_seconds, dev_dir
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if os.name != "posix":
            return
        self._thread = threading.Thread(target=self._run, name="touch-exit", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        import select

        while not self._stop.is_set():
            devices = {}
            try:
                for path, xr, yr in find_touch_devices(self.dev_dir):
                    try:
                        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                    except OSError:
                        continue
                    devices[fd] = CornerHold(xr, yr, self.hold)
            except Exception:
                log.exception("Touch-Geraete konnten nicht gelesen werden")
            if not devices:
                self._stop.wait(30)  # no touch screen (or no permission): look again later
                continue
            log.info("Notausgang: %d Touch-Geraet(e), Ecke %.0f s halten beendet die App", len(devices), self.hold)
            fired = False
            try:
                while not self._stop.is_set():
                    ready, _, _ = select.select(list(devices), [], [], 0.25)
                    now = time.monotonic()
                    for fd in ready:
                        data = os.read(fd, EVENT.size * 64)
                        for off in range(0, len(data) - EVENT.size + 1, EVENT.size):
                            _s, _u, etype, code, value = EVENT.unpack_from(data, off)
                            devices[fd].feed(etype, code, value, now)
                    if any(d.held(now) for d in devices.values()):
                        if not fired and self.active():
                            fired = True
                            log.warning("Notausgang: Ecke gehalten, beende die App")
                            self.on_exit()
                        for d in devices.values():
                            d.reset()
                    elif not any(d.since for d in devices.values()):
                        fired = False
            except OSError:
                log.warning("Touch-Geraet verschwunden, suche neu")
            finally:
                for fd in devices:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            self._stop.wait(2)
