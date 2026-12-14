"""The /go2rtc HTTP proxy must expose only the JPEG/MJPEG frame endpoints.

go2rtc's control API (api/config, api/streams) returns every stream's source
URL with the camera's RTSP credentials embedded, so the proxy has to be an
allowlist. A regression here would hand any LAN client every camera password,
which is exactly the leak this test guards against.
"""
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service"))

from app.main import app  # noqa: E402


@pytest.fixture
def client():
    return TestClient(app)


@pytest.mark.parametrize("path", [
    "api/config",
    "api/streams",
    "api/restart",
    "api",
    "",
    "api/frame.jpeg/../config",
])
def test_control_api_paths_are_refused(client, path):
    # Never proxied: a 404 from our own allowlist, never go2rtc's answer. A 502
    # (reached the proxy, go2rtc down) would mean the path slipped the gate.
    resp = client.get(f"/go2rtc/{path}")
    assert resp.status_code == 404


def test_post_is_not_allowed(client):
    # Only GET is registered now; a POST to the frame endpoint must not proxy.
    resp = client.post("/go2rtc/api/frame.jpeg")
    assert resp.status_code in (404, 405)


def _saved_camera():
    from app.services import cameras as store
    return store.add({"name": "Porch", "main_url": "rtsp://192.168.1.50:554/s1"})


def test_allowed_frame_path_reaches_the_proxy(client, data_dir):
    # go2rtc is not running in tests, so a saved camera's stream gets past the
    # gate and fails trying to reach it (502), proving it is not blocked at 404.
    cam = _saved_camera()
    resp = client.get(f"/go2rtc/api/frame.jpeg?src={cam['id']}_main")
    assert resp.status_code == 502


@pytest.mark.parametrize("query", [
    "",                                   # no stream named
    "src=demo",                           # not a saved camera
    "src=rtsp://192.168.1.50:554/s1",     # an address, not a stream name
    "src=ffmpeg:virtual",
    "src=cam_000000_main",                # right shape, unknown camera
    "src={id}_other",                     # unknown stream of a real camera
    "src={id}",
    "src={id}_main&src={id}_sub",         # exactly one name
])
def test_only_a_saved_camera_stream_is_proxied(client, data_dir, query):
    cam = _saved_camera()
    resp = client.get("/go2rtc/api/frame.jpeg?" + query.replace("{id}", cam["id"]))
    assert resp.status_code == 404


def test_only_the_stream_name_is_forwarded(data_dir, monkeypatch):
    # Anything else in the browser's query stays behind.
    import app.main as main
    cam = _saved_camera()
    seen = {}

    class _Stop(Exception):
        pass

    class _Client:
        def __init__(self, *a, **kw):
            pass

        def build_request(self, method, url, headers=None, content=None):
            seen["url"] = url
            seen["headers"] = {k.lower() for k in (headers or {})}
            raise main.httpx.ConnectError("stop here")

        async def aclose(self):
            pass

    monkeypatch.setattr(main.httpx, "AsyncClient", _Client)
    resp = TestClient(app).get(
        f"/go2rtc/api/stream.mjpeg?src={cam['id']}_sub&name=x&extra=1",
        headers={"Cookie": "session=abc", "Authorization": "Bearer t"})
    assert resp.status_code == 502
    assert seen["url"].endswith(f"/api/stream.mjpeg?src={cam['id']}_sub")
    assert "cookie" not in seen["headers"]
    assert "authorization" not in seen["headers"]


@pytest.mark.parametrize("query", ["", "src=demo", "src=rtsp://192.168.1.50/s1"])
def test_websocket_refuses_an_unknown_stream(client, data_dir, query):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/go2rtc/api/ws?" + query):
            pass


def test_proxied_stream_name_rules(data_dir):
    from app.main import _proxied_stream_name
    cam = _saved_camera()
    assert _proxied_stream_name([f"{cam['id']}_main"]) == f"{cam['id']}_main"
    assert _proxied_stream_name([f"{cam['id']}_sub"]) == f"{cam['id']}_sub"
    assert _proxied_stream_name([]) is None
    assert _proxied_stream_name(["_main"]) is None
    assert _proxied_stream_name(["glancecam_test_probe"]) is None
