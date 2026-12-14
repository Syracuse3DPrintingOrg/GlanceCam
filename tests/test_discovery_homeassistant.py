"""Home Assistant camera discovery: pure state parsing and guarded listing."""
from app.services.discovery import homeassistant


_STATES = [
    {"entity_id": "camera.front_door",
     "attributes": {"friendly_name": "Front Door"}},
    {"entity_id": "sensor.temperature", "attributes": {}},
    {"entity_id": "camera.backyard", "attributes": {}},
    "not-a-dict",
]


def test_parse_camera_states_filters_and_names():
    props = homeassistant.parse_camera_states(_STATES)
    names = [p["name"] for p in props]
    # Only the two camera.* entities, sorted by name.
    assert names == ["Backyard", "Front Door"]
    assert all(p["source"] == "homeassistant" for p in props)


def test_parse_camera_states_derives_name_from_entity():
    props = homeassistant.parse_camera_states(
        [{"entity_id": "camera.backyard", "attributes": {}}])
    assert props[0]["name"] == "Backyard"
    assert props[0]["ha_entity"] == "camera.backyard"


def test_parse_camera_states_notes_snapshot_only():
    props = homeassistant.parse_camera_states(_STATES)
    assert "snapshot" in props[0]["notes"].lower()
    assert props[0]["main_url"] is None


def test_parse_camera_states_empty():
    assert homeassistant.parse_camera_states(None) == []
    assert homeassistant.parse_camera_states([]) == []


def test_list_cameras_requires_url_and_token():
    out = homeassistant.list_cameras("", "")
    assert out["ok"] is False
    out2 = homeassistant.list_cameras("http://192.168.1.10:8123", "")
    assert out2["ok"] is False


def test_list_cameras_blocks_loopback():
    out = homeassistant.list_cameras("http://127.0.0.1:8123", "token")
    assert out["ok"] is False
    # The SSRF guard message, not a connection error.
    assert "internal address" in out["error"] or "device" in out["error"]


def test_saved_token_is_used_only_for_the_saved_address():
    from app.routers.discovery import ha_connection
    saved = ("http://ha.local:8123", "saved-token")
    # Nothing typed: the saved connection.
    assert ha_connection("", "", *saved) == saved
    # The saved address typed again (any case, trailing slash): still saved.
    assert ha_connection("HTTP://HA.local:8123/", "", *saved) == \
        ("HTTP://HA.local:8123/", "saved-token")
    # A different address with no token of its own gets no token at all.
    assert ha_connection("http://192.168.1.9:8123", "", *saved) == \
        ("http://192.168.1.9:8123", "")
    assert ha_connection("https://ha.local:8123", "", *saved) == \
        ("https://ha.local:8123", "")
    # A typed token always wins, for any address.
    assert ha_connection("http://192.168.1.9:8123", "typed", *saved) == \
        ("http://192.168.1.9:8123", "typed")
    assert ha_connection("", "typed", *saved) == ("http://ha.local:8123", "typed")


def test_listing_another_address_never_sends_the_saved_token(data_dir, monkeypatch):
    from starlette.testclient import TestClient

    from app.config import settings
    from app.main import app
    from app.routers import discovery as router

    monkeypatch.setattr(settings, "settings_password", "")
    monkeypatch.setattr(settings, "ha_base_url", "http://ha.local:8123")
    monkeypatch.setattr(settings, "ha_token", "saved-token")
    calls = []

    def fake_list(base, token, timeout=8.0):
        calls.append((base, token))
        return {"ok": False, "error": "x"}

    monkeypatch.setattr(router.homeassistant, "list_cameras", fake_list)
    client = TestClient(app)
    client.post("/api/discovery/homeassistant", json={"base_url": "http://192.168.1.9:8123"})
    client.post("/api/discovery/homeassistant", json={})
    assert calls == [("http://192.168.1.9:8123", ""),
                     ("http://ha.local:8123", "saved-token")]
