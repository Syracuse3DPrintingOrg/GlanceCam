import pytest

from app.services import cameras as store


def test_add_generates_id_and_order(data_dir):
    a = store.add({"name": "Front", "main_url": "rtsp://192.168.1.5/main"})
    b = store.add({"name": "Back", "main_url": "rtsp://192.168.1.6/main"})
    assert a["id"].startswith("cam_") and len(a["id"]) == 10  # cam_ + 6 hex
    assert a["id"] != b["id"]
    assert a["order"] == 0
    assert b["order"] == 1


def test_roundtrip_persists(data_dir):
    store.add({"name": "Front", "main_url": "rtsp://192.168.1.5/main"})
    cams = store.list_cameras()
    assert len(cams) == 1
    assert cams[0]["name"] == "Front"


def test_name_required(data_dir):
    with pytest.raises(store.CameraError):
        store.add({"main_url": "rtsp://192.168.1.5/main"})


def test_main_url_required_for_manual(data_dir):
    with pytest.raises(store.CameraError):
        store.add({"name": "No URL"})


def test_ha_source_allows_missing_main_url(data_dir):
    cam = store.add({"name": "HA Cam", "source": "homeassistant",
                     "ha_entity": "camera.front"})
    assert cam["source"] == "homeassistant"


def test_unknown_keys_dropped(data_dir):
    cam = store.add({"name": "Front", "main_url": "rtsp://x/y",
                     "evil": "nope", "order": 999})
    assert "evil" not in cam


def test_public_view_hides_secrets(data_dir):
    cam = store.add({"name": "Front", "main_url": "rtsp://x/y",
                     "username": "admin", "password": "secret"})
    pv = store.public_view(cam)
    assert pv["username"] == store.SECRET_SENTINEL
    assert pv["password"] == store.SECRET_SENTINEL
    # The stored dict still holds the real values.
    assert store.get(cam["id"])["password"] == "secret"


def test_public_view_leaves_empty_secrets_empty(data_dir):
    cam = store.add({"name": "Front", "main_url": "rtsp://x/y"})
    pv = store.public_view(cam)
    assert pv["username"] == ""
    assert pv["password"] == ""


def test_update_sentinel_keeps_stored_secret(data_dir):
    cam = store.add({"name": "Front", "main_url": "rtsp://x/y",
                     "username": "admin", "password": "secret"})
    updated = store.update(cam["id"], {"name": "Front Door",
                                       "password": store.SECRET_SENTINEL})
    assert updated["name"] == "Front Door"
    assert updated["password"] == "secret"


def test_update_new_secret_replaces(data_dir):
    cam = store.add({"name": "Front", "main_url": "rtsp://x/y",
                     "password": "old"})
    updated = store.update(cam["id"], {"password": "new"})
    assert updated["password"] == "new"


def test_update_unknown_returns_none(data_dir):
    assert store.update("cam_nope", {"name": "x"}) is None


def test_remove(data_dir):
    cam = store.add({"name": "Front", "main_url": "rtsp://x/y"})
    assert store.remove(cam["id"]) is True
    assert store.get(cam["id"]) is None
    assert store.remove(cam["id"]) is False


def test_reorder(data_dir):
    a = store.add({"name": "A", "main_url": "rtsp://x/1"})
    b = store.add({"name": "B", "main_url": "rtsp://x/2"})
    c = store.add({"name": "C", "main_url": "rtsp://x/3"})
    ordered = store.reorder([c["id"], a["id"], b["id"]])
    assert [x["name"] for x in ordered] == ["C", "A", "B"]


def test_reorder_partial_keeps_missing(data_dir):
    a = store.add({"name": "A", "main_url": "rtsp://x/1"})
    b = store.add({"name": "B", "main_url": "rtsp://x/2"})
    # Only mention b; a must still be present, ordered after.
    ordered = store.reorder([b["id"]])
    names = [x["name"] for x in ordered]
    assert names[0] == "B"
    assert "A" in names


# ---- Logins typed into an address field -------------------------------------

def test_mask_url_hides_userinfo_password_and_secret_query_values():
    m = store.mask_url
    assert m("rtsp://admin:pw123@192.168.1.5:554/s1") == \
        "rtsp://admin:__set__@192.168.1.5:554/s1"
    assert m("http://192.168.1.5/cgi-bin/api.cgi?cmd=Snap&channel=0&user=admin&password=pw123") == \
        "http://192.168.1.5/cgi-bin/api.cgi?cmd=Snap&channel=0&user=admin&password=__set__"
    assert m("http://h/snap?usr=a&PWD=pw123#frag") == "http://h/snap?usr=a&PWD=__set__#frag"
    # A password holding an @ still ends at the last one before the host.
    assert m("rtsp://admin:p@ss@h/s") == "rtsp://admin:__set__@h/s"
    # Nothing secret: returned byte for byte.
    for plain in ("rtsp://192.168.1.5:554/cam/realmonitor?channel=1&subtype=0",
                  "rtsp://admin@h/s", "http://h/a?password=", "not a url", ""):
        assert m(plain) == plain
    assert m(None) is None


def test_mask_url_can_drop_the_login_entirely():
    assert store.mask_url("rtsp://admin:pw123@h:554/s1", drop_userinfo=True) == "rtsp://h:554/s1"
    assert store.mask_url("rtsp://admin@h/s1", drop_userinfo=True) == "rtsp://h/s1"


def test_unmask_url_restores_only_what_is_still_masked():
    stored = "http://admin:pw123@h/snap?user=admin&password=q456&token=t789"
    u = store.unmask_url
    assert u(store.mask_url(stored), stored) == stored
    # The address changed around the masked secrets: they follow it.
    assert u("http://admin:__set__@h2:8080/other?password=__set__", stored) == \
        "http://admin:pw123@h2:8080/other?password=q456"
    # A retyped secret is kept as typed.
    assert u("http://admin:new@h/snap?password=__set__", stored) == \
        "http://admin:new@h/snap?password=q456"
    # Nothing masked, or nothing stored to restore from: unchanged.
    assert u("http://h/snap", stored) == "http://h/snap"
    assert u("http://a:__set__@h/", None) == "http://a:__set__@h/"


def test_public_view_masks_logins_in_addresses(data_dir):
    cam = store.add({
        "name": "Inline",
        "main_url": "rtsp://admin:pw123@192.168.1.5:554/s1",
        "sub_url": "rtsp://admin:pw123@192.168.1.5:554/s2",
        "snapshot_url": "http://192.168.1.5/snap.cgi?user=admin&password=pw123",
    })
    view = store.public_view(cam)
    assert "pw123" not in repr(view)
    assert view["main_url"] == "rtsp://admin:__set__@192.168.1.5:554/s1"
    # The stored camera is untouched, so the stream still gets its login.
    assert store.get(cam["id"])["main_url"] == "rtsp://admin:pw123@192.168.1.5:554/s1"


def test_saving_an_edit_form_unchanged_keeps_inline_logins(data_dir):
    cam = store.add({
        "name": "Inline",
        "main_url": "rtsp://admin:pw123@192.168.1.5:554/s1",
        "snapshot_url": "http://192.168.1.5/snap.cgi?user=admin&password=pw123",
    })
    view = store.public_view(cam)
    updated = store.update(cam["id"], {"name": "Renamed", "main_url": view["main_url"],
                                       "snapshot_url": view["snapshot_url"]})
    assert updated["name"] == "Renamed"
    assert updated["main_url"] == "rtsp://admin:pw123@192.168.1.5:554/s1"
    assert updated["snapshot_url"] == "http://192.168.1.5/snap.cgi?user=admin&password=pw123"


# ---- Field types and sizes ---------------------------------------------------

def test_a_field_of_the_wrong_type_is_refused(data_dir):
    import pytest
    cam = store.add({"name": "A", "main_url": "rtsp://192.168.1.5/s1"})
    for bad in ({"order": "zzz"}, {"order": 1.5}, {"order": True}, {"name": {"x": 1}},
                {"main_url": ["rtsp://h/s"]}, {"enabled": "maybe"},
                {"main_resolution": "1920x1080"}, {"main_resolution": [1920, "1080"]},
                {"name": "n" * 121}, {"main_url": "rtsp://h/" + "a" * 2048}):
        with pytest.raises(store.CameraError):
            store.update(cam["id"], bad)
    with pytest.raises(store.CameraError):
        store.add({"name": "B", "main_url": "rtsp://192.168.1.6/s1", "order": "zzz"})
    # Nothing bad was stored, so adding and listing still work.
    store.add({"name": "B", "main_url": "rtsp://192.168.1.6/s1"})
    assert [c["name"] for c in store.list_cameras()] == ["A", "B"]


def test_form_style_values_are_coerced(data_dir):
    cam = store.add({"name": "A", "main_url": "rtsp://192.168.1.5/s1",
                     "enabled": "false", "allow_self_signed": "on"})
    assert cam["enabled"] is False and cam["allow_self_signed"] is True
    updated = store.update(cam["id"], {"order": "3", "enabled": 1,
                                       "main_resolution": [2560, 1440]})
    assert updated["order"] == 3 and updated["enabled"] is True
    assert updated["main_resolution"] == [2560, 1440]
    # "Not set" stays not set: the grid reads it as the display default.
    assert store.update(cam["id"], {"fullscreen_uses_main": None})["fullscreen_uses_main"] is None


def test_source_is_held_to_known_values(data_dir):
    cam = store.add({"name": "A", "main_url": "rtsp://192.168.1.5/s1",
                     "source": "<img src=x onerror=1>"})
    assert cam["source"] == "manual"
    assert store.add({"name": "B", "main_url": "rtsp://192.168.1.6/s1",
                      "source": "reolink"})["source"] == "reolink"
    assert store.update(cam["id"], {"source": ["onvif"]})["source"] == "manual"


def test_snapshot_only_camera_can_be_added_and_edited(data_dir):
    cam = store.add({"name": "Still", "main_url": None,
                     "snapshot_url": "http://192.168.1.7/snap.jpg"})
    # The edit form posts an empty main address back; that must still save.
    updated = store.update(cam["id"], {"name": "Still 2", "main_url": "",
                                       "snapshot_url": "http://192.168.1.7/snap.jpg"})
    assert updated["name"] == "Still 2"
    import pytest
    with pytest.raises(store.CameraError):
        store.update(cam["id"], {"main_url": "", "snapshot_url": ""})
