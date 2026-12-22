"""The service tools over HTTP: who may use them, and what never comes back."""
import json

import pytest
from starlette.testclient import TestClient

from app import requestguard
from app.main import app
from app.config import settings
from app.passwords import hash_secret
from app.services import cameraport, cameras, credentials, servicelog
from app.services.commission import assess, run
from app.services.discovery import jobs

SECRET = "Harbour-View-26!"


@pytest.fixture
def web(data_dir):
    jobs.reset()
    return TestClient(app, base_url="http://192.168.1.20:9292")


@pytest.mark.parametrize("origin, host, site, fine", [
    ("", "192.168.1.20:9292", "", True), ("http://192.168.1.20:9292", "192.168.1.20:9292", "", True),
    ("http://evil.example", "192.168.1.20:9292", "cross-site", False),
    ("http://192.168.1.20:8000", "192.168.1.20:9292", "same-site", False),
    ("null", "192.168.1.20:9292", "", False), ("https://cam.example.org", "cam.example.org", "", True),
    ("http://glance.local", "glance.local:80", "", True),
    # Behind a proxy that rewrites Host, the browser's own verdict counts.
    ("https://cam.example.org", "app:8000", "same-origin", True)])
def test_origin(origin, host, site, fine):
    assert requestguard.same_origin(origin, host, site) is fine


def test_names_that_belong_to_this_network(monkeypatch):
    for host in ("192.168.1.20:9292", "[fe80::1]:9292", "glance.local", "nas:9292", "cam.lan"):
        assert requestguard.local_name(host)
    for host in ("evil.example", "192.168.1.20.evil.example", "", "a:b:c"):
        assert not requestguard.local_name(host)
    monkeypatch.setenv("GLANCECAM_HOSTS", "cam.example.org, other.example.org")
    assert requestguard.local_name("cam.example.org:443")


def test_another_website_cannot_change_anything(web):
    evil = {"Origin": "http://evil.example"}
    for method, path in (("POST", "/api/cameras"), ("POST", "/api/service/commission"),
                         ("DELETE", "/api/cameras/cam_1"), ("POST", "/api/camera-port/start"),
                         ("PATCH", "/api/networks")):
        assert web.request(method, path, headers=evil, content="{}").status_code == 403
    assert web.get("/api/cameras", headers=evil).status_code == 200
    # Rebinding: the page and this device share a public name.
    bound = {"Host": "evil.example", "Origin": "http://evil.example"}
    assert web.get("/api/service/log", headers=bound).status_code == 403
    assert web.post("/api/service/diagnose", headers=bound, content="{}").status_code == 403


def test_the_settings_password_covers_reading_too(web, monkeypatch):
    monkeypatch.setattr(settings, "settings_password", hash_secret("open sesame"))
    for path in ("/api/service/log", "/api/service/log.csv", "/api/service/profiles",
                 "/api/service/factory-logins", "/api/networks", "/api/camera-port",
                 "/api/credentials"):
        assert web.get(path).status_code == 401, path
    for path in ("/networks", "/commissioning", "/profiles", "/diagnostics", "/camera-port",
                 "/logins", "/service-log"):
        got = web.get(path, follow_redirects=False)
        assert got.status_code == 303 and got.headers["location"] == f"/login?next={path}"


def test_only_private_cameras(web, monkeypatch):
    called = []
    monkeypatch.setattr(assess, "look", lambda *a: called.append(a))
    for host in ("8.8.8.8", "127.0.0.1", "169.254.169.254", "", "no such host"):
        got = web.post("/api/service/assess", json={"host": host})
        assert got.status_code == 400, host
    assert not called


def make_profile(web, **more):
    admin = credentials.add("Admin", "admin", SECRET)["id"]
    got = web.post("/api/service/profiles", json={"name": "Site", "login_id": admin, **more})
    assert got.status_code == 200, got.text
    return got.json()


def test_commissioning_job(web, monkeypatch):
    seen = []

    def go(self):
        seen.append((self.host, self.name, self.new_ip, self.login))
        self.steps = [{"label": "Connect", "status": "done", "detail": ""}]
        self.result = "Complete"
        self._changed()
        return self.view()
    monkeypatch.setattr(run.Run, "go", go)
    p = make_profile(web, addressing="static", first="10.0.5.20", gateway="10.0.5.1")
    body = {"profile_id": p["id"], "username": "admin", "password": "typed-secret-1", "cameras": [
        {"host": "10.0.0.8", "name": "One"}, {"host": "10.0.0.9", "address": "10.0.5.20"}]}
    started = web.post("/api/service/commission", json=body)
    assert started.status_code == 200, started.text
    for _ in range(50):
        got = web.get(f"/api/service/commission/{started.json()['job_id']}")
        if got.json()["status"] == "done":
            break
    assert [r["result"] for r in got.json()["results"]] == ["Complete", "Complete"]
    # The address given by hand is not handed out a second time.
    assert sorted((h, a) for h, _n, a, _l in seen) == [
        ("10.0.0.8", "10.0.5.21"), ("10.0.0.9", "10.0.5.20")]
    assert "typed-secret-1" not in got.text and SECRET not in got.text


@pytest.mark.parametrize("cams, words", [
    ([], "between 1"), ([{"host": "10.0.0.8"}, {"host": "10.0.0.8"}], "twice"),
    ([{"host": "10.0.0.8", "address": "10.9.9.9"}], "have to be in"),
    ([{"host": "10.0.0.8", "address": "x"}], "not valid"), ([{"host": "8.8.8.8"}], "private")])
def test_commissioning_refuses_what_makes_no_sense(web, cams, words):
    p = make_profile(web, addressing="static", first="10.0.5.20")
    got = web.post("/api/service/commission", json={"profile_id": p["id"], "cameras": cams})
    assert got.status_code == 400 and words in got.json()["detail"]


def test_a_profile_whose_login_is_gone(web):
    p = make_profile(web)
    credentials.remove(p["login_id"])
    got = web.post("/api/service/commission", json={"profile_id": p["id"],
                                                    "cameras": [{"host": "10.0.0.8"}]})
    assert got.status_code == 400 and "no longer saved" in got.json()["detail"]


def test_the_log_and_its_file(web):
    servicelog.add("Commissioned", "Complete", name="Gate", mac="c0:56:e3:00:00:01",
                   login_id="cred_1", login="Admin (admin)")
    row, = web.get("/api/service/log").json()
    assert row["name"] == "Gate" and "login_id" not in row
    got = web.get("/api/service/log.csv")
    assert "attachment" in got.headers["content-disposition"] and "Gate" in got.text
    assert web.delete(f"/api/service/log/{row['id']}").status_code == 200
    assert web.get("/api/service/log").json() == []


def test_factory_logins_are_masked_when_they_are_somebodys(web):
    web.post("/api/service/factory-logins", json={
        "maker": "Hikvision", "username": "admin", "password": "Distributor1"})
    got = web.get("/api/service/factory-logins")
    assert len(got.json()["makers"]) >= 40 and "Distributor1" not in got.text


def test_the_camera_port_is_not_there_on_other_machines(web, monkeypatch):
    monkeypatch.setattr(cameraport, "SOCKET_PATH", "/nowhere/port.sock")
    got = web.get("/api/camera-port").json()
    assert got["available"] is False and got["session"] is None
    assert web.post("/api/camera-port/start", json={"port": "eth0"}).status_code == 409


def test_the_port_you_came_in_on_is_not_taken(web, monkeypatch):
    port = {"name": "eth0", "addresses": ["testserver-address"]}
    monkeypatch.setattr(cameraport, "status",
                        lambda: {"available": True, "ports": [port], "session": None})
    asked = []
    monkeypatch.setattr(cameraport, "ask", lambda r: asked.append(r) or {"ok": True})
    monkeypatch.setattr("app.routers.service._served_at", lambda request: "testserver-address")
    got = web.post("/api/camera-port/start", json={"port": "eth0", "force": True})
    assert got.status_code == 409 and got.json()["code"] == "here" and not asked
    monkeypatch.setattr("app.routers.service._served_at", lambda request: "192.168.1.21")
    assert web.post("/api/camera-port/start", json={"port": "eth0"}).status_code == 200
    assert asked == [{"cmd": "start", "port": "eth0", "force": False}]


def test_a_diagnosis_of_a_saved_camera_uses_its_login_and_keeps_it(web, monkeypatch):
    from app.services.diagnostics import checks
    cam = cameras.add({"name": "Door", "main_url": "rtsp://10.0.0.8:554/x", "username": "u",
                       "password": SECRET})
    given = {}

    def fake_run(**args):
        given.update(args)
        return {"address": "10.0.0.8", "maker": "", "model": "", "serial": "", "firmware": "",
                "mac": "", "time": "", "result": "fail", "lines": [
                    {"key": "x", "label": "Clock", "status": "fail", "found": "Off.", "advice": ""}]}
    monkeypatch.setattr(checks, "run", fake_run)
    job = web.post("/api/service/diagnose", json={"camera_id": cam["id"]}).json()["job_id"]
    for _ in range(50):
        got = web.get(f"/api/service/diagnose/{job}")
        if got.json()["status"] == "done":
            break
    assert given["password"] == SECRET and given["host"] == "10.0.0.8"
    assert SECRET not in got.text and "Clock: Off." in got.json()["results"]["text"]
    assert servicelog.entries()[0]["result"] == "Problems"
    assert json.dumps(servicelog.entries()).count(SECRET) == 0


def test_a_sign_in_ends_with_the_camera_page_and_with_the_password(web, monkeypatch):
    from app.services.relay import Relay, relay
    from app.templating import end_sign_ins
    monkeypatch.setattr(settings, "settings_password", hash_secret("open sesame"))
    other = TestClient(app, base_url="http://192.168.1.20:9292")
    for browser in (web, other):
        assert browser.post("/api/login", json={"password": "open sesame"}).status_code == 200
        assert browser.get("/api/networks").status_code == 200

    class Server:
        def close(self):
            pass
    assert relay.after == end_sign_ins and Relay().after() is None
    monkeypatch.setattr(relay, "server", Server())
    monkeypatch.setattr(cameraport, "ask", lambda r: {"ok": True})
    # Whoever gives the port back stays signed in. A cookie the camera saw does not.
    assert web.post("/api/camera-port/stop").status_code == 200
    assert web.get("/api/networks").status_code == 200
    assert other.get("/api/networks").status_code == 401

    other.post("/api/login", json={"password": "open sesame"})
    assert web.post("/api/settings", json={"settings_password": "another one"}).status_code == 200
    assert web.get("/api/networks").status_code == 200
    assert other.get("/api/networks").status_code == 401


def test_the_relay_serves_one_browser_only(data_dir):
    import asyncio

    from app.services import relay as module

    async def scenario():
        async def camera(reader, writer):
            writer.write(b"camera says " + await reader.read(100))
            await writer.drain()
            writer.close()
        server = await asyncio.start_server(camera, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        ended = []
        r = module.Relay()
        r.after = lambda: ended.append(1)

        async def visit():
            reader, writer = await asyncio.open_connection("127.0.0.1", module.PORT)
            writer.write(b"hello")
            got = await asyncio.wait_for(reader.read(100), 3)
            writer.close()
            return got
        await r.open("127.0.0.1", port, "127.0.0.1")
        mine = await visit()
        r.client = "192.168.1.77"
        try:
            theirs = await visit()
        except ConnectionError:
            theirs = b""
        await r.close()
        await r.close()
        server.close()
        return mine, theirs, ended
    assert asyncio.run(scenario()) == (b"camera says hello", b"", [1])
