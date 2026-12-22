"""Camera CRUD API. Responses never carry credentials (public_view)."""
from __future__ import annotations

import asyncio
import secrets
from urllib.parse import urlsplit

import anyio
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..services import cameras as store
from ..services import credentials
from ..services import go2rtc
from ..services import netguard
from ..services.commission import known
from ..services.discovery import neighbors, rtsp, search
from ..services.discovery.identify import clean_host

router = APIRouter(prefix="/api/cameras", tags=["cameras"])


async def _backfill_soon(camera: dict) -> None:
    """After a save, give go2rtc a moment to connect the stream, then learn and
    store its codec/resolution. Fire-and-forget so the save response is instant;
    any failure is swallowed by ``backfill_camera``. The device behind the
    address is learned at the same time, while it is still in the neighbour
    table from being set up."""
    if not camera.get("mac"):
        mac = await anyio.to_thread.run_sync(
            lambda: neighbors.mac_of(search.host_ip(store.stream_host(camera))))
        if mac:
            store.learn_mac(camera["id"], mac)
    await asyncio.sleep(3)
    await go2rtc.backfill_camera(camera)


async def _applied(camera: dict) -> dict:
    """Hand a saved change to the stream engine and return the public view.

    The old streams are dropped first, so a sub stream or a login that was
    removed does not live on there.
    """
    await go2rtc.remove_camera(camera["id"])
    if camera.get("enabled", True) is not False:
        await go2rtc.sync_camera(camera)
    asyncio.create_task(_backfill_soon(camera))
    return store.public_view(camera)


async def _payload(request: Request) -> dict:
    try:
        data = await request.json()
    except ValueError:
        data = dict(await request.form())
    return data if isinstance(data, dict) else {}


def _apply_credential(data: dict) -> dict:
    """Fill username/password from a saved set when ``credential_id`` is given.

    A typed username/password already in the payload wins, so a saved set only
    fills what was left blank. ``credential_id`` is not a camera field, so it is
    stripped here and never persisted.
    """
    cred_id = data.pop("credential_id", None)
    log_id = data.pop("log_id", None)
    resolved = known.login_for(log_id, data.get("main_url") or data.get("snapshot_url"))
    if resolved is None:
        resolved = credentials.resolve(cred_id or "")
    if resolved is not None:
        user, pw = resolved
        if not data.get("username"):
            data["username"] = user
        if not data.get("password"):
            data["password"] = pw
    return data


def _url_host(url: str) -> str:
    """The host of a stream/snapshot URL, lowercased, or empty for a bad URL.

    Pure and side-effect free so it is unit tested on its own. Feeds
    ``GET /api/cameras/urls`` so the discovery UI can match a scanned device to
    a camera already on the grid without ever seeing a password.
    """
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


@router.get("")
async def list_all():
    return [store.public_view(c) for c in store.list_cameras()]


@router.get("/urls")
async def list_urls():
    """A credential-free map of what is already on the grid, for discovery.

    The add-camera flow marks a scanned device as "already added" by matching
    its host (and path) or Home Assistant entity against this list. Only
    ``id``, ``host``, ``main_url`` and ``ha_entity`` come back, so no username,
    password, or other field is exposed to the browser.
    """
    out = []
    for cam in store.list_cameras():
        main_url = cam.get("main_url") or ""
        out.append({
            "id": cam.get("id"),
            "host": _url_host(main_url),
            "main_url": store.mask_url(main_url, drop_userinfo=True) or None,
            "ha_entity": cam.get("ha_entity"),
        })
    return out


@router.post("")
async def create(request: Request):
    data = await _payload(request)
    data = await anyio.to_thread.run_sync(lambda: _apply_credential(data))
    try:
        cam = store.add(data)
    except store.CameraError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    return await _applied(cam)


@router.patch("/{camera_id}")
async def edit(camera_id: str, request: Request):
    data = await _payload(request)
    data = await anyio.to_thread.run_sync(lambda: _apply_credential(data))
    try:
        cam = store.update(camera_id, data)
    except store.CameraError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    if cam is None:
        return JSONResponse({"detail": "No such camera."}, status_code=404)
    return await _applied(cam)


@router.post("/{camera_id}/replace")
async def replace(camera_id: str, request: Request):
    """Put a new device in this camera's place, keeping its name, position and
    layout tiles."""
    data = await _payload(request)
    data = await anyio.to_thread.run_sync(lambda: _apply_credential(data))
    try:
        cam = store.replace(camera_id, data)
    except store.CameraError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    if cam is None:
        return JSONResponse({"detail": "No such camera."}, status_code=404)
    return await _applied(cam)


@router.post("/{camera_id}/address")
async def change_address(camera_id: str, request: Request):
    """Follow a camera that moved to another address.

    The stored login goes to the new address, so the device there must be the
    one that was saved: its MAC has to match.
    """
    cam = store.get(camera_id)
    if cam is None:
        return JSONResponse({"detail": "No such camera."}, status_code=404)
    host = clean_host(str((await _payload(request)).get("host") or ""))
    if not host or await anyio.to_thread.run_sync(
            lambda: netguard.is_blocked_fetch_host(host, fail_closed=True)):
        return JSONResponse({"detail": netguard.BLOCKED_HOST_MESSAGE}, status_code=400)
    found = await anyio.to_thread.run_sync(
        lambda: neighbors.mac_of(search.host_ip(host)))
    if not found or found != cam.get("mac"):
        return JSONResponse(
            {"detail": "The device at that address is not this camera. Search "
                       "again, or replace the camera instead."}, status_code=409)
    return await _applied(store.rehost(camera_id, host) or cam)


@router.delete("/{camera_id}")
async def delete(camera_id: str):
    if not store.remove(camera_id):
        return JSONResponse({"detail": "No such camera."}, status_code=404)
    await go2rtc.remove_camera(camera_id)
    return {"ok": True}


@router.post("/reorder")
async def reorder(request: Request):
    data = await _payload(request)
    ids = data.get("ids")
    if not isinstance(ids, list):
        return JSONResponse({"detail": "Expected an 'ids' list."}, status_code=400)
    cams = store.reorder([str(i) for i in ids])
    return [store.public_view(c) for c in cams]


async def _engine_reads(data: dict, url: str) -> dict:
    """Try an address the stream engine opens itself (HTTP, RTMP and others)."""
    name = f"glancecam_test_{secrets.token_hex(4)}"
    result = None
    try:
        async with httpx.AsyncClient(timeout=go2rtc._TIMEOUT) as client:
            await client.put(f"{go2rtc._base()}/api/streams",
                             params={"name": name, "src": go2rtc._stream_src(data, url)})
            # The engine connects to a camera only while something watches, so
            # ask for a frame and read what it learned from that.
            try:
                await client.get(f"{go2rtc._base()}/api/frame.jpeg", params={"src": name})
            except (httpx.HTTPError, OSError):
                pass
            result = await go2rtc.probe(name)
    except (httpx.HTTPError, OSError):
        pass
    finally:
        await go2rtc.remove_stream(name)
    if result:
        return {"ok": True, **result}
    return {"ok": False, "error": "Could not read a stream from that address."}


@router.post("/test")
async def test(request: Request):
    """Try a stream address WITHOUT saving it, SSRF fail-closed.

    Returns ``{ok, codec?, resolution?, error?}``. With a ``camera_id``, masked
    values in the request stand for what that camera has stored, but only for
    the address it is stored with.
    """
    data = await _payload(request)
    saved = store.get(str(data.pop("camera_id", "") or ""))
    data = _apply_credential(data)
    url = str(data.get("url") or data.get("main_url") or "").strip()
    if saved:
        same_host = _url_host(url) == store.stream_host(saved)
        for field in ("username", "password"):
            if data.get(field) == store.SECRET_SENTINEL:
                data[field] = saved.get(field) or "" if same_host else ""
        if same_host:
            url = store.unmask_url(url, saved.get("main_url"))
    if not url:
        return {"ok": False, "error": "Enter a stream address to test."}
    try:
        store.check_stream_url(url)
    except store.CameraError as exc:
        return {"ok": False, "error": str(exc)}

    # A test URL is arbitrary user input, so refuse an internal/unresolvable
    # target (fail closed) before opening it.
    if await anyio.to_thread.run_sync(lambda: netguard.guard_url(url, fail_closed=True)):
        return {"ok": False, "error": netguard.BLOCKED_HOST_MESSAGE}

    if url.lower().startswith("rtsp://"):
        got = await anyio.to_thread.run_sync(lambda: rtsp.describe(
            url, str(data.get("username") or ""), str(data.get("password") or "")))
        if got["status"] == rtsp.OK:
            return {"ok": True, "codec": got["codec"], "resolution": None}
        return {"ok": False, "error": rtsp.MESSAGES[got["status"]]}
    return await _engine_reads(data, url)
