"""Working out a camera's streams, and stopping at the first refused login."""
import pytest

from app.services.discovery import identify, lanscan, neighbors, onvif, reolink


@pytest.fixture
def device(monkeypatch):
    """A device with a web port and RTSP; ONVIF off unless a test turns it on."""
    monkeypatch.setattr(lanscan, "_open_ports", lambda ip, t: [554, 80])
    monkeypatch.setattr(neighbors, "mac_of", lambda ip: "")
    monkeypatch.setattr(onvif, "find_service", lambda *a, **k: "")


def _paths(answers):
    asked = []

    def describe(url, user="", pw=""):
        asked.append(url)
        for part, status in answers.items():
            if part in url:
                return {"status": status, "codec": "H264" if status == "ok" else None}
        return {"status": "missing", "codec": None}
    return describe, asked


def test_common_paths_pairs_the_sub_stream():
    describe, _ = _paths({"Channels/101": "ok", "Channels/102": "ok"})
    out = identify.common_paths("192.168.1.9", "admin", "pw", "", describe)
    channel = out["channels"][0]
    assert channel["main_url"].endswith("/101") and channel["sub_url"].endswith("/102")
    assert out["brand"] == "Hikvision"


def test_a_shared_path_does_not_name_a_brand():
    describe, _ = _paths({"/stream1": "ok"})
    out = identify.common_paths("192.168.1.9", "", "", "", describe)
    assert out["brand"] == "" and out["channels"][0]["name"] == "Camera"


def test_a_refused_login_ends_the_search():
    describe, asked = _paths({"rtsp": "login"})
    out = identify.common_paths("192.168.1.9", "admin", "wrong", "", describe)
    assert out["auth"] and not out["ok"] and len(asked) == 1


def test_a_silent_port_is_not_asked_again():
    describe, asked = _paths({":554": "silent", ":8554": "silent"})
    out = identify.common_paths("192.168.1.9", "", "", "", describe)
    assert not out["ok"] and "RTSP" in out["error"] and len(asked) == 2


def test_onvif_refusal_is_not_followed_by_other_attempts(device, monkeypatch):
    monkeypatch.setattr(onvif, "find_service", lambda *a, **k: "http://192.168.1.9/onvif")
    monkeypatch.setattr(onvif, "get_device", lambda *a, **k: {
        "ok": False, "auth": True, "error": "no"})
    monkeypatch.setattr(reolink, "probe", lambda *a: pytest.fail("tried again"))
    monkeypatch.setattr(identify, "common_paths", lambda *a: pytest.fail("tried again"))
    assert identify.identify("192.168.1.9", "admin", "wrong", "Reolink")["auth"]


def test_recorder_channels_get_their_own_names(device, monkeypatch):
    monkeypatch.setattr(onvif, "find_service", lambda *a, **k: "http://192.168.1.9/onvif")
    monkeypatch.setattr(onvif, "get_device", lambda *a, **k: {
        "ok": True, "device": {"manufacturer": "Acme", "model": "N2"},
        "channels": [{"name": "", "main_url": "rtsp://192.168.1.9/1"},
                     {"name": "", "main_url": "rtsp://192.168.1.9/2"}]})
    out = identify.identify("192.168.1.9", "admin", "pw")
    assert [c["name"] for c in out["channels"]] == ["Acme N2 1", "Acme N2 2"]
    assert {c["source"] for c in out["channels"]} == {"onvif"}


def test_clean_host():
    assert identify.clean_host(" http://admin:pw@192.168.1.9:80/x ") == "192.168.1.9"
    assert identify.clean_host("cam.local") == "cam.local"
    assert identify.clean_host("") == ""


def test_a_reolink_camera_without_onvif_gives_its_channels(monkeypatch):
    # With the maker's own proposals, not a shortened copy: their fields once
    # clashed with the channel's.
    from app.services.discovery import identify, lanscan, neighbors, onvif, reolink
    monkeypatch.setattr(lanscan, "_open_ports", lambda ip, t: [80, 443, 554])
    monkeypatch.setattr(neighbors, "mac_of", lambda ip: "ec:71:db:00:00:01")
    monkeypatch.setattr(onvif, "find_service", lambda *a: "")
    monkeypatch.setattr(reolink, "probe", lambda host, user, pw: {
        "ok": True, "device": {"model": "Duo 2 PoE"},
        "proposals": reolink.build_proposals(host, [{"channel": 0}], {"model": "Duo 2 PoE"})})
    got = identify.identify("10.0.0.9", "admin", "pw")
    assert got["ok"] and got["model"] == "Duo 2 PoE"
    channel, = got["channels"]
    assert channel["source"] == "reolink"
    assert channel["main_url"] == "rtsp://10.0.0.9/h264Preview_01_main"
