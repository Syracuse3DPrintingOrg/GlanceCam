"""Replacing a camera, following one that moved, and the pages' access rules."""
import pytest
from starlette.testclient import TestClient

from app.config import settings
from app.main import app
from app.passwords import hash_secret
from app.services import cameras as store
from app.services import layouts
from app.services.discovery import neighbors

_MAC = "aa:bb:cc:00:00:01"


@pytest.fixture
def client(data_dir, monkeypatch):
    monkeypatch.setattr(neighbors, "table", lambda: {})
    return TestClient(app)


def _door(**kw):
    return store.add({"name": "Front Door", "main_url": "rtsp://192.168.1.50:554/s1",
                      "sub_url": "rtsp://192.168.1.50:554/s2", "username": "admin",
                      "password": "old", "main_codec": "H265", "enabled": False,
                      "snapshot_url": "http://192.168.1.50:8080/a.jpg", **kw})


def test_replace_keeps_the_place_and_nothing_of_the_device(client):
    store.add({"name": "Yard", "main_url": "rtsp://192.168.1.51/s"})
    cam = _door()
    store.learn_mac(cam["id"], _MAC)
    layouts.save_layout({"name": "L", "cols": 1, "rows": 1, "cells": [
        {"camera_id": cam["id"], "col": 0, "row": 0}]})
    r = client.post(f"/api/cameras/{cam['id']}/replace",
                    json={"id": "cam_evil", "order": 9, "main_url": "rtsp://192.168.1.60/x",
                          "username": "u2", "password": "new", "mac": "11:11:11:11:11:11"})
    assert r.status_code == 200 and r.json()["password"] == "__set__"
    now = store.get(cam["id"])
    assert (now["name"], now["order"], now["enabled"]) == ("Front Door", 1, False)
    assert (now["main_url"], now["password"]) == ("rtsp://192.168.1.60/x", "new")
    assert not now["sub_url"] and not now["snapshot_url"] and not now["main_codec"]
    assert now["mac"] == "" and now["rev"] == cam["rev"] + 1
    assert layouts.list_layouts()[0]["cells"][0]["camera_id"] == cam["id"]


def test_a_bad_replacement_changes_nothing(client):
    cam = _door()
    assert client.post(f"/api/cameras/{cam['id']}/replace", json={}).status_code == 400
    assert store.get(cam["id"]) == cam
    assert client.post("/api/cameras/cam_none/replace",
                       json={"main_url": "rtsp://192.168.1.2/"}).status_code == 404


def test_a_moved_camera_is_followed_only_when_it_is_the_same_device(client, monkeypatch):
    cam = _door()
    store.learn_mac(cam["id"], _MAC)
    url = f"/api/cameras/{cam['id']}/address"
    monkeypatch.setattr(neighbors, "table", lambda: {"192.168.1.77": "aa:bb:cc:00:00:99"})
    assert client.post(url, json={"host": "192.168.1.77"}).status_code == 409
    monkeypatch.setattr(neighbors, "table", lambda: {"192.168.1.77": _MAC})
    assert client.post(url, json={"host": "127.0.0.1"}).status_code == 400
    assert client.post(url, json={"host": "192.168.1.77"}).status_code == 200
    now = store.get(cam["id"])
    assert now["main_url"] == "rtsp://192.168.1.77:554/s1"
    assert now["snapshot_url"] == "http://192.168.1.77:8080/a.jpg"
    assert now["password"] == "old" and now["mac"] == _MAC


def test_a_camera_without_a_known_device_cannot_be_moved(client):
    cam = _door()
    assert client.post(f"/api/cameras/{cam['id']}/address",
                       json={"host": "192.168.1.77"}).status_code == 409


@pytest.mark.parametrize("url", ["exec:id", "ffmpeg:rtsp://a/b#raw=x", "file:///etc/passwd",
                                 "echo:x", "192.168.1.5"])
def test_only_network_addresses_are_streams(client, url):
    r = client.post("/api/cameras", json={"name": "x", "main_url": url})
    assert r.status_code == 400
    assert client.post("/api/cameras/test", json={"url": url}).json()["ok"] is False


def test_test_does_not_send_a_stored_login_elsewhere(client, monkeypatch):
    from app.services.discovery import rtsp
    cam = _door()
    used = []
    monkeypatch.setattr(rtsp, "describe", lambda url, u="", p="": used.append((u, p)) or {
        "status": "ok", "codec": "H264"})
    body = {"camera_id": cam["id"], "username": "__set__", "password": "__set__"}
    client.post("/api/cameras/test", json={**body, "url": "rtsp://192.168.1.50:554/other"})
    client.post("/api/cameras/test", json={**body, "url": "rtsp://192.168.1.99:554/s1"})
    assert used == [("admin", "old"), ("", "")]


def test_the_password_covers_every_setup_page(client, monkeypatch):
    cam = _door()
    pages = ["/cameras", "/cameras/add", f"/cameras/{cam['id']}", "/layouts", "/settings", "/system"]
    for page in pages:
        assert client.get(page).status_code == 200, page
    monkeypatch.setattr(settings, "settings_password", hash_secret("pw"))
    for page in pages:
        r = client.get(page, follow_redirects=False)
        assert r.headers["location"] == f"/login?next={page}", page
    assert client.get("/").status_code == 200
    assert client.get("/api/discovery/scan/default").status_code == 401
    assert client.post("/api/discovery/identify", json={"host": "x"}).status_code == 401
    assert 'data-next="/layouts"' in client.get("/login?next=/layouts").text
    for bad in ("//evil.example", "https://evil.example", "/cameras/../x", "/%5cevil"):
        assert 'data-next="/cameras"' in client.get("/login", params={"next": bad}).text


def test_names_are_escaped_in_the_pages(client):
    cam = _door(name="<img src=x onerror=1>")
    for page in ("/", "/cameras", f"/cameras/{cam['id']}", f"/cameras/add?replace={cam['id']}"):
        assert "<img src=x" not in client.get(page).text, page


def test_discovery_refuses_internal_hosts(client):
    r = client.post("/api/discovery/identify", json={"host": "127.0.0.1"})
    assert r.json()["ok"] is False
    assert client.post("/api/discovery/scan", json={"cidr": "8.8.8.0/24"}).status_code == 400
