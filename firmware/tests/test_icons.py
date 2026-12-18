# Copyright (c) 2026 Cooper81 - MIT License
"""Pictures on app tiles: from the web page, from the program folder, or from an address the user typed."""
import copy

import httpx
import pytest
from fastapi.testclient import TestClient

from dennshub.config import DEFAULTS
from dennshub.icons import Icons, image_type, page_icons
from dennshub.main import create_app

TOKEN = "t0ken"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20
JPG = b"\xff\xd8\xff" + b"y" * 20
PAGE = b"""<html><head><link rel="shortcut icon" href="/small.ico" sizes="16x16">
<link rel="apple-touch-icon" href="/touch.png"></head></html>"""
SERVED = {"http://site/": PAGE, "http://site/touch.png": PNG, "http://site/mine.jpg": JPG, "http://site/nothing": b"<html></html>"}


def factory():
    def handler(request: httpx.Request):
        body = SERVED.get(str(request.url))
        return httpx.Response(200, content=body) if body is not None else httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def client(tmp_path):
    cfg = copy.deepcopy(DEFAULTS)
    cfg.update(data_dir=str(tmp_path), auth={"token": TOKEN})
    return TestClient(create_app(cfg, install_client=factory), client=("10.0.0.5", 5000))


def tile(c, tid):
    return next(t for t in c.get("/api/tiles").json()["tiles"] if t["id"] == tid)


def icon(c, app_id):
    return c.get(f"/api/apps/{app_id}/icon")


@pytest.mark.parametrize("data,ext", [(PNG, "png"), (JPG, "jpg"), (b"GIF89a..", "gif"), (b"RIFF1234WEBPxx", "webp"),
                                      (b"\x00\x00\x01\x00xx", "ico"), (b"<?xml?><svg/>", "svg"), (b"<html>", None), (b"MZ..", None)])
def test_images_are_recognised_by_content(data, ext):
    assert image_type(data) == ext


def test_page_icons_prefers_the_large_touch_icon():
    urls = page_icons(PAGE.decode(), "http://site/sub/")
    assert urls[0] == "http://site/touch.png" and urls[-1] == "http://site/favicon.ico"


def test_web_app_gets_the_icon_of_its_page(tmp_path):
    with client(tmp_path) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "web", "title": "Site", "url": "http://site/"})
        assert tile(c, "app_site")["image"].startswith("/api/apps/site/icon?v=")
        r = icon(c, "site")
        assert r.content == PNG and r.headers["content-type"] == "image/png"
        assert "sandbox" in r.headers["content-security-policy"]


def test_own_picture_wins_and_can_be_removed_again(tmp_path):
    with client(tmp_path) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "web", "title": "Site", "url": "http://site/", "icon_url": "http://site/mine.jpg"})
        assert icon(c, "site").content == JPG
        view = c.get("/api/config/tiles", headers=AUTH).json()
        t = next(t for p in view["pages"] for t in p["tiles"] if t["id"] == "app_site")
        assert t["icon_url"] == "http://site/mine.jpg" and t["app_id"] == "site"
        assert c.put("/api/apps/site", headers=AUTH, json={"icon_url": ""}).status_code == 200
        assert icon(c, "site").content == PNG


def test_address_that_is_no_picture_is_refused(tmp_path):
    with client(tmp_path) as c:
        c.post("/api/apps/install", headers=AUTH, json={"kind": "web", "title": "N", "url": "http://site/nothing"})
        assert tile(c, "app_n")["image"] is None  # no icon anywhere: the line symbol stays
        for bad in ("http://site/", "http://site/404", "file:///etc/passwd"):
            assert c.put("/api/apps/n", headers=AUTH, json={"icon_url": bad}).status_code == 422
        assert c.put("/api/apps/n", json={"icon_url": "http://site/mine.jpg"}).status_code == 401
        assert c.put("/api/apps/nope", headers=AUTH, json={"icon_url": "http://site/mine.jpg"}).status_code == 404


def test_config_app_can_get_an_own_picture_and_removal_deletes_pictures(tmp_path):
    with client(tmp_path) as c:
        assert c.put("/api/apps/iptv", headers=AUTH, json={"icon_url": "http://site/mine.jpg"}).status_code == 200
        assert icon(c, "iptv").content == JPG
        c.post("/api/apps/install", headers=AUTH, json={"kind": "web", "title": "Site", "url": "http://site/"})
        c.delete("/api/apps/site", headers=AUTH)
        assert not list((tmp_path / "icons").glob("site.*"))


def test_program_logo_is_taken_from_its_folder(tmp_path):
    assets = tmp_path / "apps" / "iptv" / "data" / "flutter_assets" / "assets" / "branding"
    assets.mkdir(parents=True)
    (assets / "logo.png").write_bytes(PNG)
    (tmp_path / "apps" / "iptv" / "denns_iptv").write_bytes(b"x")
    with client(tmp_path) as c:
        assert icon(c, "iptv").content == PNG
    other = tmp_path / "other"
    (other / "share").mkdir(parents=True)
    (other / "share" / "icon-256.png").write_bytes(PNG)
    (other / "share" / "photo.png").write_bytes(PNG * 9)
    assert Icons.program_icon(other).name == "icon-256.png"
    assert Icons.program_icon(tmp_path / "missing") is None
