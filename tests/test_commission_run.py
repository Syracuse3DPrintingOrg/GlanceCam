"""A whole commissioning, from what is asked first to what is written down."""
import json

import pytest
from fake_cameras import Axis, Dahua, Hikvision, Onvif, Reolink, client

from app.services import cameraport, cameras, credentials, servicelog
from app.services.commission import (assess, base, factory, known, profiles, reolink_driver, run,
                                     signin)
from app.services.commission.base import LoginRefused, SetupError
from app.services.discovery import identify, lanscan, neighbors, onvif, rtsp

GOOD = "Harbour-View-26!"
WATCH = "Watch-Only-2026!"
HOST = "192.168.1.64"


@pytest.fixture
def bench(data_dir, monkeypatch):
    """Put one stand-in camera at HOST and give back a function that runs it."""
    def put(fake, ports=(80, 554), mac=""):
        http = client(fake)
        monkeypatch.setattr(lanscan, "_open_ports", lambda ip, _t: list(ports))
        monkeypatch.setattr(assess, "mac_of", lambda host: mac)
        monkeypatch.setattr(base.httpx, "Client", lambda **_kw: http)
        monkeypatch.setattr(http, "close", lambda: None)
        monkeypatch.setattr(onvif, "probe_client", lambda: http)
        monkeypatch.setattr(reolink_driver.time, "sleep", lambda _s: None)
        monkeypatch.setattr(identify, "identify", lambda host, *_a: {
            "ok": True, "error": "", "channels": [{
                "source": "manual", "name": "", "main_url": f"rtsp://{host}:554/main",
                "sub_url": None, "snapshot_url": None}]})
        monkeypatch.setattr(rtsp, "describe", lambda *_a: {"status": rtsp.OK, "codec": "H264"})
        return fake
    return put


def profile(**more):
    admin = credentials.add("Site admin", "admin", GOOD)["id"]
    viewer = credentials.add("Site viewer", "viewer", WATCH)["id"]
    return profiles.save({"name": "Harbour", "login_id": admin, "viewer_id": viewer,
                          "ntp": "time.example.net", "zone": "America/New_York", **more})


def steps(view):
    return {s["label"]: s["status"] for s in view["steps"]}


@pytest.mark.parametrize("fake, user", [
    (Hikvision, "admin"), (lambda: Dahua(init=1), "admin"), (Axis, "root"),
    (lambda: Dahua(init=0), "admin"), (Reolink, "admin"), (Onvif, "admin")])
def test_a_new_camera_ends_up_locked_and_on_live_view(bench, monkeypatch, fake, user):
    camera = bench(fake())
    monkeypatch.setattr(neighbors, "camera_maker", lambda mac: camera.maker)
    view = run.Run({"host": HOST, "name": "Front Door"}, {"how": signin.FACTORY}, profile()).go()
    assert view["result"] == "Complete", view["steps"]
    assert camera.users[user][0] == GOOD and camera.users["viewer"][0] == WATCH
    assert camera.refused == 0
    saved = cameras.get(view["camera_id"])
    assert (saved["name"], saved["username"], saved["password"]) == ("Front Door", "viewer", WATCH)
    entry = servicelog.entries()[0]
    assert entry["result"] == "Complete" and entry["login"] == f"Site admin ({user})"
    # Nothing a browser or a file for the customer gets may hold a password.
    for text in (json.dumps(view), json.dumps(entry), servicelog.to_csv([entry])):
        assert GOOD not in text and WATCH not in text


def test_a_camera_set_up_before_gets_no_factory_login(bench):
    camera = bench(Hikvision(True, "Somebody1"))
    view = run.Run({"host": HOST}, {"how": signin.FACTORY}, profile()).go()
    assert view["result"] == "Failed" and camera.refused == 0
    assert "set up before" in view["steps"][-1]["detail"]
    assert not cameras.list_cameras()


def test_factory_logins_stop_at_the_limit(data_dir, monkeypatch):
    tried = []

    def refuse(found, username, password, self_signed):
        tried.append(username)
        raise LoginRefused("no")
    monkeypatch.setattr(signin, "_try", refuse)
    for n in range(5):
        factory.add("Uniview", f"user{n}", "Password1")
    found = {"host": HOST, "mac": "48:ea:63:00:00:05", "maker": "Uniview", "state": "",
             "family": "", "ports": [80]}
    with pytest.raises(LoginRefused):
        signin.sign_in(found, signin.FACTORY)
    assert len(tried) == factory.MAX_TRIES
    with pytest.raises(SetupError, match="attempts"):
        signin.sign_in(found, signin.FACTORY)
    # The same camera at another address is still the same camera.
    with pytest.raises(SetupError, match="attempts"):
        signin.sign_in({**found, "host": "192.168.1.65"}, signin.FACTORY)
    assert len(tried) == factory.MAX_TRIES


def test_a_lock_ends_the_factory_logins_at_once(data_dir, monkeypatch):
    tried = []

    def locked(found, username, password, self_signed):
        tried.append(username)
        raise LoginRefused("The camera has locked its account for a while.")
    monkeypatch.setattr(signin, "_try", locked)
    found = {"host": HOST, "mac": "", "maker": "Speco", "state": "", "family": "", "ports": [80]}
    with pytest.raises(LoginRefused, match="locked"):
        signin.sign_in(found, signin.FACTORY)
    assert len(tried) == 1


def test_unconfirmed_factory_logins_are_shown_and_not_tried(data_dir):
    hanwha = factory.entry("Samsung")
    assert hanwha["logins"] and not factory.logins("Samsung")
    assert factory.logins("Hangzhou Hikvision Digital Technology") == [("admin", "12345")]
    assert factory.logins("Hikvision", set_up=True) == []
    factory.add("Hikvision", "admin", "Distributor1")
    assert factory.logins("Hikvision", set_up=True) == [("admin", "Distributor1")]
    assert "Distributor1" not in json.dumps(factory.additions())


def test_a_refused_password_change_keeps_the_address(bench):
    camera = bench(Onvif())
    weak = credentials.add("Weak here", "admin", "Good4ONV")["id"]   # one short for this camera
    p = {**profile(addressing="dhcp"), "login_id": weak, "viewer_id": ""}
    view = run.Run({"host": HOST, "maker": "Uniview"}, {"how": signin.FACTORY}, p).go()
    got = steps(view)
    assert view["result"] == "Incomplete"
    assert got["Administrator password"] == "failed" and got["Address"] == "skipped"
    assert "address" not in camera.set and camera.users["admin"][0] == "123456"
    assert "Streams" not in got and servicelog.entries()[0]["login_id"] == ""


def test_nothing_there_is_said_once(bench):
    bench(Hikvision(), ports=())
    view = run.Run({"host": HOST}, {"how": signin.FACTORY}, profile()).go()
    assert view["result"] == "Failed" and len(view["steps"]) == 1


def test_a_camera_on_the_camera_port_is_saved_where_it_will_live(bench, monkeypatch):
    alias, mac = "198.18.92.10", "c0:56:e3:00:00:01"
    bench(Hikvision(), mac=mac)
    port = {"alias": alias, "ip": "192.168.1.64", "mac": mac}
    monkeypatch.setattr(cameraport, "device", lambda host: dict(port) if host == alias else {})
    asked = []
    monkeypatch.setattr(cameraport, "ask",
                        lambda r: (asked.append(r), port.update(ip=r["ip"])) and {})
    monkeypatch.setattr(run.time, "sleep", lambda _s: None)
    p = profile(addressing="static", first="10.0.5.20", prefix=24, gateway="10.0.5.1")
    view = run.Run({"host": alias, "name": "Gate", "address": "10.0.5.20"},
                   {"how": signin.FACTORY}, p).go()
    assert view["result"] == "Complete", view["steps"]
    assert asked == [{"cmd": "look", "ip": "10.0.5.20"}]
    saved = cameras.get(view["camera_id"])
    assert saved["main_url"] == "rtsp://10.0.5.20:554/main" and saved["mac"] == mac
    entry = servicelog.entries()[0]
    assert (entry["address"], entry["previous_address"]) == ("10.0.5.20", "192.168.1.64")
    assert alias not in json.dumps(view["steps"]) + json.dumps(entry)


def test_a_camera_that_moves_by_dhcp_is_recognised_later(bench, monkeypatch):
    alias, mac = "198.18.92.10", "c0:56:e3:00:00:01"
    bench(Hikvision(), mac=mac)
    monkeypatch.setattr(cameraport, "device",
                        lambda host: {"alias": alias, "ip": HOST, "mac": mac})
    view = run.Run({"host": alias, "name": "Gate"}, {"how": signin.FACTORY},
                   profile(addressing="dhcp")).go()
    assert view["result"] == "Complete" and not cameras.list_cameras()
    entry = servicelog.commissioned()[mac]
    monkeypatch.setattr(neighbors, "mac_of", lambda ip: mac if ip == "10.0.5.77" else "")
    assert known.login_for(entry["id"], "10.0.5.77") == ("admin", GOOD)
    # Another device at the address does not get the login.
    assert known.login_for(entry["id"], "10.0.5.78") is None
    assert known.login_for("log_unknown", "10.0.5.77") is None


def test_profiles_are_checked(data_dir):
    good = profile()
    assert good["streams"] and good["addressing"] == "keep"
    weak = credentials.add("Weak", "admin", "short1")["id"]
    spaced = credentials.add("Odd", "admin", "has space 12")["id"]
    for change, words in (
            ({"name": " "}, "name"), ({"login_id": ""}, "administrator"),
            ({"login_id": weak}, "8 characters"), ({"login_id": spaced}, "refuse others"),
            ({"viewer_id": good["login_id"]}, "another one"), ({"ntp": "bad host!"}, "time server"),
            ({"zone": "Mars/Base"}, "time zone"),
            ({"addressing": "static"}, "first address"),
            ({"addressing": "static", "first": "8.8.8.8"}, "private"),
            ({"addressing": "static", "first": "10.0.5.0"}, "own"),
            ({"addressing": "static", "first": "10.0.5.9", "gateway": "10.0.6.1"}, "outside")):
        with pytest.raises(profiles.ProfileError, match=words):
            profiles.check({**good, **change})
    assert profiles.uses(good["login_id"]) == "Harbour"


def test_fixed_addresses_skip_what_is_taken(data_dir, monkeypatch):
    monkeypatch.setattr(neighbors, "table", lambda: {"10.0.5.22": "aa:bb:cc:dd:ee:ff"})
    p = {"first": "10.0.5.20", "prefix": 24, "gateway": "10.0.5.21"}
    cameras.add({"name": "A", "main_url": "rtsp://10.0.5.23/x"})
    assert run.static_addresses(p, 3) == ["10.0.5.20", "10.0.5.24", "10.0.5.25"]
    with pytest.raises(profiles.ProfileError, match="not enough"):
        profiles.addresses({**p, "prefix": 29, "first": "10.0.5.17"}, 20, set())


def test_a_spreadsheet_does_not_run_a_camera_name(data_dir):
    servicelog.add("Commissioned", "Complete", name="=HYPERLINK(1)", model="+1")
    text = servicelog.to_csv(servicelog.entries())
    assert "'=HYPERLINK(1)" in text and "'+1" in text
    assert servicelog.entries("hyperlink") and not servicelog.entries("nothing here")
