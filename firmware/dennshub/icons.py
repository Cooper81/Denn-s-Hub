# Copyright (c) 2026 Cooper81 - MIT License
"""Pictures for app tiles.

Order: a picture the user chose (URL in the editor) > the picture of the app itself (web page: its touch icon or
favicon; program: a logo shipped with it) > the built-in line symbol. Downloads are stored in data_dir/icons, so the
tiles look right without a network. Only real image files are accepted, with a size limit.
"""
from __future__ import annotations

import logging
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

import httpx

from .appinstall import InstallError, validate_url

log = logging.getLogger("dennshub.icons")

MAX_ICON = 2 * 1024 * 1024
MAX_PAGE = 1024 * 1024
TYPES = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp", "ico": "image/x-icon",
         "svg": "image/svg+xml"}


def image_type(data: bytes) -> str | None:
    """File extension by content (never trust a name or a Content-Type)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "ico"
    head = data[:1000].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head):
        return "svg"
    return None


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: list[tuple[int, str]] = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        rel = a.get("rel", "").lower().split()
        if tag != "link" or not a.get("href") or not any(r in ("icon", "apple-touch-icon", "apple-touch-icon-precomposed") for r in rel):
            return
        size = max((int(n) for n in re.findall(r"(\d+)x\d+", a.get("sizes", ""))), default=0)
        if any(r.startswith("apple-touch-icon") for r in rel):
            size = size or 180  # made for home screens: sharp
        elif a["href"].lower().split("?")[0].endswith(".svg"):
            size = 512
        self.found.append((size, a["href"]))


def page_icons(html: str, base: str) -> list[str]:
    """Icon addresses of a web page, best (largest) first, followed by the usual fallback places."""
    parser = _Links()
    try:
        parser.feed(html)
    except Exception:  # broken HTML must not stop the fallbacks
        pass
    urls = [urljoin(base, href) for _, href in sorted(parser.found, key=lambda f: -f[0])]
    urls += [urljoin(base, "/apple-touch-icon.png"), urljoin(base, "/favicon.ico")]
    return list(dict.fromkeys(u for u in urls if u.startswith(("http://", "https://"))))


class Icons:
    def __init__(self, data_dir: str | Path, client_factory=None):
        self.dir = Path(data_dir) / "icons"
        self._client_factory = client_factory or (lambda: httpx.Client(timeout=15.0, follow_redirects=True, max_redirects=5,
                                                                       headers={"User-Agent": "DennsHub"}))

    # ---------- stored pictures ----------

    def _find(self, app_id: str, kind: str) -> Path | None:
        return next((p for ext in TYPES for p in [self.dir / f"{app_id}.{kind}.{ext}"] if p.is_file()), None)

    def _delete(self, app_id: str, kind: str) -> None:
        for ext in TYPES:
            (self.dir / f"{app_id}.{kind}.{ext}").unlink(missing_ok=True)

    def _store(self, app_id: str, kind: str, data: bytes, ext: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / f"{app_id}.{kind}.tmp"
        tmp.write_bytes(data)
        self._delete(app_id, kind)
        os.replace(tmp, self.dir / f"{app_id}.{kind}.{ext}")

    def custom_url(self, app_id: str) -> str:
        try:
            return (self.dir / f"{app_id}.url").read_text(encoding="utf-8").strip() if self._find(app_id, "custom") else ""
        except OSError:
            return ""

    def remove(self, app_id: str) -> None:
        self._delete(app_id, "custom")
        self._delete(app_id, "auto")
        (self.dir / f"{app_id}.url").unlink(missing_ok=True)

    # ---------- downloads (blocking: run in a thread) ----------

    @staticmethod
    def _get(client, url: str, limit: int) -> tuple[bytes, str]:
        with client.stream("GET", url) as r:
            if r.status_code >= 400:
                raise InstallError(f"Der Server antwortet mit {r.status_code}")
            data = bytearray()
            for chunk in r.iter_bytes(1 << 15):
                data += chunk
                if len(data) > limit:
                    raise InstallError("Die Datei ist zu gross")
            return bytes(data), str(r.url)

    def set_custom(self, app_id: str, url: str) -> None:
        """A picture from an address the user typed. An empty address removes it again."""
        if not url.strip():
            self._delete(app_id, "custom")
            (self.dir / f"{app_id}.url").unlink(missing_ok=True)
            return
        url = validate_url(url)
        try:
            with self._client_factory() as client:
                data, _ = self._get(client, url, MAX_ICON)
        except httpx.HTTPError as exc:
            raise InstallError(f"Bild konnte nicht geladen werden ({type(exc).__name__})")
        ext = image_type(data)
        if not ext:
            raise InstallError("Unter dieser Adresse liegt kein Bild (PNG, JPG, WEBP, GIF, SVG oder ICO)")
        self._store(app_id, "custom", data, ext)
        (self.dir / f"{app_id}.url").write_text(url, encoding="utf-8")

    def fetch_web(self, app_id: str, page_url: str) -> bool:
        """Looks for the icon of a web page and stores it. Never raises: without one the line symbol stays."""
        self._delete(app_id, "auto")
        try:
            with self._client_factory() as client:
                try:
                    body, final = self._get(client, validate_url(page_url), MAX_PAGE)
                    candidates = page_icons(body.decode("utf-8", "replace"), final)
                except (InstallError, httpx.HTTPError):
                    candidates = page_icons("", page_url)  # e.g. a huge page: still try the usual places
                for url in candidates[:6]:
                    try:
                        data, _ = self._get(client, url, MAX_ICON)
                    except (InstallError, httpx.HTTPError):
                        continue
                    ext = image_type(data)
                    if ext:
                        self._store(app_id, "auto", data, ext)
                        return True
        except Exception:
            log.warning("Kein Symbol fuer %s", app_id, exc_info=True)
        return False

    # ---------- what a tile shows ----------

    @staticmethod
    def program_icon(folder: Path) -> Path | None:
        """A logo shipped with a program: Flutter apps carry it in their assets, others have an icon/logo file."""
        if not folder.is_dir():
            return None
        preferred = folder / "data" / "flutter_assets" / "assets" / "branding" / "logo.png"
        if preferred.is_file() and preferred.stat().st_size <= MAX_ICON:
            return preferred
        found = []
        for depth in range(5):
            for p in folder.glob("/".join(["*"] * (depth + 1))):
                name = p.stem.lower()
                if (p.suffix.lower() in (".png", ".svg", ".webp") and re.match(r"(app[_-]?)?(icon|logo)([_-]\d+)?$", name)
                        and p.is_file() and not p.is_symlink() and p.stat().st_size <= MAX_ICON):
                    found.append(p)
            if found:
                return max(found, key=lambda p: p.stat().st_size)
        return None

    def path_for(self, app_id: str, program_dirs: list[Path]) -> Path | None:
        path = self._find(app_id, "custom") or self._find(app_id, "auto")
        if path:
            return path
        for folder in program_dirs:
            path = self.program_icon(folder)
            if path:
                return path
        return None
