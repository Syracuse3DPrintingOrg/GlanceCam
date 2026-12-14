"""Bounded still-image fetches: size cap, deadline, and type by content."""
import asyncio

import httpx
import pytest

from app.services import snapshots

_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _fetch(handler, **kw):
    async def go():
        async with _client(handler) as client:
            return await snapshots.fetch(client, "http://192.168.1.50/snap.jpg", **kw)
    return asyncio.run(go())


def test_image_type_goes_by_the_bytes():
    assert snapshots.image_type(_JPEG) == "image/jpeg"
    assert snapshots.image_type(b"\x89PNG\r\n\x1a\n....") == "image/png"
    assert snapshots.image_type(b"GIF89a....") == "image/gif"
    assert snapshots.image_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert snapshots.image_type(b"BM....") == "image/bmp"
    for not_image in (b"", b"<html><script>1</script></html>", b"<svg xmlns=", b"--frame\r\n"):
        assert snapshots.image_type(not_image) is None


def test_fetch_returns_status_and_body():
    status, body = _fetch(lambda req: httpx.Response(200, content=_JPEG))
    assert status == 200 and body == _JPEG


def test_fetch_stops_at_the_size_cap():
    class _Endless(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                yield b"x" * 65536

    with pytest.raises(snapshots.SnapshotError):
        _fetch(lambda req: httpx.Response(200, stream=_Endless()), max_bytes=1_000_000)
    assert issubclass(snapshots.SnapshotError, OSError)


def test_fetch_stops_at_the_deadline():
    class _Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                await asyncio.sleep(0.02)
                yield b"x"

    with pytest.raises(snapshots.SnapshotError):
        _fetch(lambda req: httpx.Response(200, stream=_Slow()), deadline=0.2)


def _snapshot_response(monkeypatch, data_dir, upstream):
    """GET /cam/<id>/snapshot with the camera's snapshot URL answered by ``upstream``."""
    from starlette.testclient import TestClient

    from app.config import settings
    from app.main import app
    from app.routers import ui
    from app.services import cameras as store

    def handler(request):
        if request.url.host == "192.168.1.50":
            return upstream
        return httpx.Response(404)          # the go2rtc frame fallback

    real_client = httpx.AsyncClient
    monkeypatch.setattr(ui.httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(ui.netguard, "guard_url", lambda url, fail_closed=False: False)
    monkeypatch.setattr(settings, "settings_password", "")
    cam = store.add({"name": "Porch", "main_url": "rtsp://192.168.1.50/s1",
                     "snapshot_url": "http://192.168.1.50/snap.jpg"})
    return TestClient(app).get(f"/cam/{cam['id']}/snapshot")


def test_snapshot_route_serves_a_picture_as_a_picture(monkeypatch, data_dir):
    resp = _snapshot_response(
        monkeypatch, data_dir,
        httpx.Response(200, content=_JPEG, headers={"content-type": "text/html"}))
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/jpeg"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.content == _JPEG


def test_snapshot_route_never_relays_a_page(monkeypatch, data_dir):
    resp = _snapshot_response(
        monkeypatch, data_dir,
        httpx.Response(200, content=b"<html><script>1</script></html>",
                       headers={"content-type": "text/html"}))
    assert resp.status_code == 404
    assert "<script>" not in resp.text
