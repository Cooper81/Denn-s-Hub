# Copyright (c) 2026 Cooper81 - MIT License
"""Data sources. Each returns {value, unit, percent, text, details}.
Mock data for development, real Raspberry Pi data via psutil.
PC/Claude data arrives from the Windows companion (later milestone)."""
from __future__ import annotations

import random
import time
from pathlib import Path


class Walk:
    def __init__(self, v: float, lo: float, hi: float, step: float):
        self.v, self.lo, self.hi, self.step = v, lo, hi, step

    def next(self) -> float:
        self.v = min(self.hi, max(self.lo, self.v + random.uniform(-self.step, self.step)))
        return self.v


def _d(label: str, value: str) -> dict:
    return {"label": label, "value": value}


def _fmt(n: int) -> str:
    return f"{n:,}".replace(",", ".")


class PiSources:
    """Real data from the Raspberry Pi itself."""

    def get(self, tile_id: str) -> dict | None:
        if tile_id != "pi":
            return None
        import psutil

        temp = None
        z = Path("/sys/class/thermal/thermal_zone0/temp")
        if z.exists():
            try:
                temp = int(z.read_text().strip()) / 1000
            except Exception:
                pass
        if temp is None:  # dev machines
            temps = getattr(psutil, "sensors_temperatures", lambda: {})()
            for entries in temps.values():
                if entries:
                    temp = entries[0].current
                    break
        cpu = psutil.cpu_percent()
        vm = psutil.virtual_memory()
        up = int(time.time() - psutil.boot_time())
        val = temp if temp is not None else cpu
        unit = "°C" if temp is not None else "%"
        return dict(value=round(val), unit=unit, percent=val, text=f"{val:.0f} {unit}", details=[
            _d("CPU-Last", f"{cpu:.0f} %"), _d("RAM", f"{vm.percent:.0f} %"),
            _d("Temperatur", f"{temp:.0f} °C" if temp is not None else "n/a"),
            _d("Uptime", f"{up // 3600} h {(up % 3600) // 60} min")])


class MockSources:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.w = {
            "pve_cpu": Walk(22, 2, 95, 6), "pve_ram": Walk(61, 40, 90, 1.5), "pve_load": Walk(35, 5, 95, 5),
            "pve_down": Walk(3, 0, 60, 6), "pve_up": Walk(1, 0, 30, 3),
            "cpu": Walk(30, 3, 98, 9), "ram": Walk(55, 30, 92, 2), "temp": Walk(52, 35, 88, 2.5),
            "gpu": Walk(20, 0, 99, 12), "vram": Walk(40, 10, 90, 3), "down": Walk(8, 0, 90, 12),
            "up": Walk(1.5, 0, 20, 2),
        }
        self.tokens_today = 740_000
        self.pi = PiSources()

    def get(self, tile_id: str) -> dict | None:
        if tile_id == "pi":
            try:
                return self.pi.get("pi")
            except Exception:
                return dict(value=48, unit="°C", percent=48, text="48 °C", details=[_d("Modus", "Mock")])
        fn = getattr(self, f"_{tile_id}", None)
        return fn() if fn else None

    def _cpu(self):
        v = self.w["cpu"].next()
        return dict(value=round(v), unit="%", percent=v, text=f"{v:.0f} %", details=[
            _d("Kerne / Threads", "8 / 16"), _d("Takt", f"{3.4 + v / 100:.2f} GHz"),
            _d("Prozesse", str(240 + int(v))), _d("Temperatur", f"{self.w['temp'].v:.0f} °C")])

    def _ram(self):
        v = self.w["ram"].next()
        total = 32
        return dict(value=round(v), unit="%", percent=v, text=f"{v:.0f} %", details=[
            _d("Belegt", f"{total * v / 100:.1f} GB"), _d("Frei", f"{total * (1 - v / 100):.1f} GB"),
            _d("Gesamt", f"{total} GB"), _d("Auslagerung", "2.1 GB")])

    def _disk(self):
        drives = [("C:", 512, 71), ("D:", 2000, 43), ("E:", 4000, 88)]
        worst = max(p for _, _, p in drives)
        return dict(value=worst, unit="%", percent=worst, text=f"{worst} %", details=[
            _d(f"{n} ({s} GB)", f"{p} % belegt") for n, s, p in drives])

    def _temp(self):
        v = self.w["temp"].next()
        return dict(value=round(v), unit="°C", percent=v, text=f"{v:.0f} °C", details=[
            _d("CPU", f"{v:.0f} °C"), _d("GPU", f"{v + 6:.0f} °C"), _d("SSD", f"{v - 8:.0f} °C"),
            _d("Lüfter Gehäuse", f"{900 + int(v * 6)} U/min")])

    def _gpu(self):
        v = self.w["gpu"].next()
        vr = self.w["vram"].next()
        return dict(value=round(v), unit="%", percent=v, text=f"{v:.0f} %", details=[
            _d("VRAM", f"{vr * 0.16:.1f} / 16 GB"), _d("Temperatur", f"{self.w['temp'].v + 6:.0f} °C"),
            _d("Takt", f"{1200 + int(v * 12)} MHz")])

    def _net(self):
        d, u = self.w["down"].next(), self.w["up"].next()
        return dict(value=round(d, 1), unit="MB/s", percent=min(100, d), text=f"↓ {d:.1f} MB/s", details=[
            _d("Download", f"{d:.1f} MB/s"), _d("Upload", f"{u:.1f} MB/s"),
            _d("Adapter", "Ethernet 2.5G"), _d("Latenz", f"{8 + int(d) % 7} ms")])

    # ---- demo data for the Proxmox page (real data comes from the Proxmox API in a later step) ----
    def _pve_cpu(self):
        v = self.w["pve_cpu"].next()
        return dict(value=round(v), unit="%", percent=v, text=f"{v:.0f} %", details=[
            _d("Prozessor", "Intel Xeon E-2278G"), _d("Kerne / Threads", "8 / 16"), _d("Knoten", "pve")])

    def _pve_ram(self):
        v = self.w["pve_ram"].next()
        return dict(value=round(v), unit="%", percent=v, text=f"{v:.0f} %", details=[
            _d("Belegt", f"{64 * v / 100:.1f} GB"), _d("Frei", f"{64 * (1 - v / 100):.1f} GB"), _d("Gesamt", "64 GB")])

    def _pve_guests(self):
        guests = [("100", "homeassistant", "VM", "running", 8), ("101", "nodered", "CT", "running", 3),
                  ("102", "pihole", "CT", "running", 1), ("103", "nextcloud", "VM", "running", 12),
                  ("104", "plex", "VM", "running", 18), ("105", "paperless", "CT", "running", 4),
                  ("106", "win11-test", "VM", "stopped", 0), ("107", "backup-srv", "CT", "stopped", 0),
                  ("108", "gitea", "CT", "running", 2)]
        run = sum(1 for g in guests if g[3] == "running")
        return dict(value=run, unit="", percent=run / len(guests) * 100, text=f"{run} / {len(guests)}",
                    sub="laufen", details=[_d(f"{g[2]} {g[0]} · {g[1]}", f"{g[4]} % CPU" if g[3] == "running" else "gestoppt")
                                           for g in guests])

    def _pve_storage(self):
        pools = [("local", 100, 38), ("local-zfs", 1800, 64), ("nas-backup", 8000, 81)]
        worst = max(p[2] for p in pools)
        return dict(value=worst, unit="%", percent=worst, text=f"{worst} %", sub="höchste Belegung", details=[
            _d(f"{n} ({s} GB)", f"{p} % belegt") for n, s, p in pools])

    def _pve_load(self):
        v = self.w["pve_load"].next()
        return dict(value=round(v), unit="%", percent=v, text=f"{v / 100 * 8:.2f}", sub="Load Ø pro Minute", details=[
            _d("Load 1 min", f"{v / 100 * 8:.2f}"), _d("Load 5 min", f"{v / 100 * 7:.2f}"),
            _d("Load 15 min", f"{v / 100 * 6:.2f}"), _d("IO-Wartezeit", "0.4 %")])

    def _pve_net(self):
        d, u = self.w["pve_down"].next(), self.w["pve_up"].next()
        return dict(value=round(d, 1), unit="MB/s", percent=min(100, d), text=f"↓ {d:.1f} MB/s", details=[
            _d("Empfangen", f"{d:.1f} MB/s"), _d("Gesendet", f"{u:.1f} MB/s"), _d("Bridge", "vmbr0")])

    def _pve_backup(self):
        return dict(value=1, unit="", percent=None, text="OK", sub="vor 6 h · 7 Gäste", level="ok", details=[
            _d("Letzter Lauf", "heute 03:00"), _d("Dauer", "14 min"), _d("Gäste gesichert", "7"),
            _d("Nächster Lauf", "morgen 03:00")])

    def _pve_uptime(self):
        return dict(value=12, unit="d", percent=None, text="12 d 4 h", sub="Proxmox VE 8.3", details=[
            _d("Laufzeit", "12 Tage 4 Stunden"), _d("Version", "pve-manager 8.3.2"), _d("Kernel", "6.8.12-4-pve")])

    def _claude(self):
        self.tokens_today += random.randint(0, 900)
        t = self.tokens_today
        budget = next((x for x in self.cfg["tiles"] if x["id"] == "claude"), {}).get("daily_budget", 2_000_000)
        pct = min(100, t / budget * 100)
        return dict(value=t, unit="Tokens", percent=pct, text=f"{pct:.0f} %",
                    sub="Woche 34 % · Reset in 2 h 10 min", details=[
            _d("Session (5 h)", f"{t / 1e6:.2f} Mio · {pct:.0f} %"), _d("Session-Reset", "in 2 h 10 min"),
            _d("Woche (7 Tage)", "3.91 Mio · 34 %"), _d("Heute", _fmt(t)), _d("Monat (30 Tage)", "14.22 Mio"),
            _d("Opus", _fmt(int(t * 0.2))), _d("Sonnet", _fmt(int(t * 0.7))),
            _d("Haiku", _fmt(int(t * 0.1))), _d("Kosten heute", f"{t / 1_000_000 * 4.2:.2f} $")])
