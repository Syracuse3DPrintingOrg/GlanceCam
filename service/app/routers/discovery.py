"""Discovery endpoints: network search, camera identification, Home Assistant.

A search is a background job (a sweep is slower than a request should block
on): ``POST /api/discovery/scan`` starts one and returns a ``job_id``,
``GET /api/discovery/scan/{job_id}`` polls it, and only one runs at a time (a
second start answers 409). ``POST /api/discovery/identify`` takes one device
and a login and answers with the streams it offers.

Every user-supplied host or URL is passed through the SSRF guard fail-closed
before any server-side fetch, so an internal or unresolvable target is refused
rather than probed.

Passwords never come back. A discovery proposal carries the ``username`` the
user typed but no password: the browser keeps the password it collected and
sends it again with the add or test call. This router only ever receives a
password (to probe a device the user chose) and never returns one.
"""
from __future__ import annotations

import ipaddress
import secrets

import anyio
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from ..config import settings
from ..services import cameras as store
from ..services import credentials, go2rtc, netguard, networks, servicelog, snapshots
from ..services.commission import known
from ..services.discovery import homeassistant, identify, jobs, lanscan, search

router = APIRouter(prefix="/api/discovery", tags=["discovery"])

_NO_CACHE = {"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache",
             **snapshots.NOSNIFF}
_PREVIEW_TIMEOUT = 5.0


def _resolve_creds(data: dict) -> tuple[str, str]:
    """The (username, password) to probe with, from a saved set or the payload.

    When ``credential_id`` names a saved set it wins, so the browser never has
    to hold the password. Otherwise the username/password typed into the request
    are used. Either way the values are used only to reach the device and are
    never echoed back.
    """
    resolved = known.login_for(data.get("log_id"), data.get("host") or data.get("url"))
    if resolved is None:
        resolved = credentials.resolve(data.get("credential_id") or "")
    if resolved is not None:
        return resolved
    return data.get("username") or "", data.get("password") or ""


def classify_preview_url(url: str) -> str:
    """Classify a preview target as ``'image'``, ``'rtsp'``, or ``'unknown'``.

    Pure and side-effect free so it is unit tested on its own. Only http(s) and
    rtsp are honoured; anything else (file://, a bare host, a data: URL) is
    ``'unknown'`` and the endpoint refuses it before any fetch.
    """
    scheme = (url or "").strip().split("://", 1)[0].lower() if "://" in (url or "") else ""
    if scheme in ("http", "https"):
        return "image"
    if scheme == "rtsp":
        return "rtsp"
    return "unknown"


async def _payload(request: Request) -> dict:
    try:
        data = await request.json()
    except ValueError:
        data = dict(await request.form())
    return data if isinstance(data, dict) else {}


def _saved_cameras() -> list:
    """What the search needs to recognise a camera that is already saved."""
    return [{"id": cam.get("id"), "name": cam.get("name"), "mac": cam.get("mac") or "",
             "ip": search.host_ip(store.stream_host(cam))}
            for cam in store.list_cameras()]


@router.get("/scan/default")
async def scan_default(request: Request):
    """The network ranges a search covers, so the page can show them."""
    client = request.client.host if request.client else ""
    ranges = await anyio.to_thread.run_sync(lambda: networks.chosen(client))
    return {"cidr": ", ".join(ranges), "dockerish": not ranges}


@router.post("/scan")
async def start_scan(request: Request):
    """Search the network for cameras. Returns ``{job_id}``, or 409 when busy."""
    data = await _payload(request)
    client = request.client.host if request.client else ""
    typed = str(data.get("cidr") or "").strip()
    listed = await anyio.to_thread.run_sync(lambda: networks.listing(client))
    cidr = typed or ", ".join(r["cidr"] for r in listed if r["search"])
    if not cidr:
        return JSONResponse(
            {"detail": "No network is chosen for the search. Enter a range like "
                       "192.168.1.0/24, or choose one under Networks."}, status_code=400)
    try:
        ranges = [str(net) for net in lanscan.parse_ranges(cidr)]
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    cidr = ", ".join(ranges)
    known_ranges = [ipaddress.ip_network(r["cidr"]) for r in listed]
    for net in ranges if typed else ():
        # Kept, so cameras on a second network are found again next time. Part
        # of a listed network is a one-off look and is not.
        if not any(ipaddress.ip_network(net).subnet_of(have) for have in known_ranges):
            try:
                networks.add(net)
            except ValueError:
                pass  # the list is full: search it all the same

    def _job(report):
        found = search.run(cidr, report=report)
        macs = {row["ip"]: row["mac"] for row in found["cameras"] if row["mac"]}
        for cam in _saved_cameras():
            if not cam["mac"] and cam["ip"] in macs:
                store.learn_mac(cam["id"], macs[cam["ip"]])
        return found

    try:
        job_id = jobs.start(_job)
    except jobs.JobBusy as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409)
    return {"job_id": job_id, "cidr": cidr}


@router.get("/scan/{job_id}")
async def scan_status(job_id: str):
    """Poll a search: ``{id, status, progress, results, error}``.

    Finished rows say which saved cameras they are, worked out on each request
    so a camera added since the search shows as saved.
    """
    job = jobs.public(jobs.get(job_id, "search"))
    if job is None:
        return JSONResponse({"detail": "That search has expired. Search again."},
                            status_code=404)
    if job["status"] == "done" and isinstance(job["results"], dict):
        saved = await anyio.to_thread.run_sync(_saved_cameras)
        rows = search.match_saved(job["results"]["cameras"], saved)
        log = await anyio.to_thread.run_sync(servicelog.commissioned)
        job["results"] = {**job["results"], "cameras": search.match_commissioned(rows, log)}
    return job


@router.post("/identify")
async def identify_camera(request: Request):
    """Find the streams one device offers: ``{ok, auth, error, brand, model,
    channels}``. The login is used to ask the camera and never returned."""
    data = await _payload(request)
    host = identify.clean_host(str(data.get("host") or ""))
    if not host:
        return {"ok": False, "auth": False, "error": "Enter the camera's address."}
    if await anyio.to_thread.run_sync(
            lambda: netguard.is_blocked_fetch_host(host, fail_closed=True)):
        return {"ok": False, "auth": False, "error": netguard.BLOCKED_HOST_MESSAGE}
    username, password = await anyio.to_thread.run_sync(lambda: _resolve_creds(data))
    result = await anyio.to_thread.run_sync(lambda: identify.identify(
        host, username, password, str(data.get("hint") or "")[:40]))
    return {**result, "host": host}


def ha_connection(req_base: str, req_token: str,
                  saved_base: str, saved_token: str) -> tuple[str, str]:
    """The ``(base_url, token)`` a Home Assistant listing should use.

    The saved token belongs to the saved address: it is used only when the
    request names no address or the saved one. A request for any other address
    must bring its own token. Pure, so the rule is unit tested on its own.
    """
    req_base = (req_base or "").strip()
    req_token = (req_token or "").strip()
    saved_base = (saved_base or "").strip()
    base = req_base or saved_base
    if req_token:
        return base, req_token
    if base.rstrip("/").lower() == saved_base.rstrip("/").lower():
        return base, (saved_token or "").strip()
    return base, ""


@router.post("/homeassistant")
async def homeassistant_discover(request: Request):
    """List Home Assistant camera entities as proposals.

    Falls back to the saved HA connection when the request omits it. When the
    request supplies a base URL and token with ``save: true`` and the listing
    succeeds, the connection is persisted so later discovery does not need it
    re-entered. The token is never echoed back in the response.
    """
    data = await _payload(request)
    base, token = ha_connection(str(data.get("base_url") or ""),
                                str(data.get("token") or ""),
                                settings.ha_base_url, settings.ha_token)
    result = await anyio.to_thread.run_sync(
        lambda: homeassistant.list_cameras(base, token))
    if result.get("ok") and data.get("save") and data.get("base_url") \
            and data.get("token"):
        try:
            settings.save({"ha_base_url": base, "ha_token": token})
        except OSError:
            pass  # a read-only data dir must not fail the discovery itself
    return result


@router.get("/homeassistant/{entity}/picture")
async def homeassistant_picture(entity: str):
    """The current picture of one entity, from the saved Home Assistant."""
    found = await homeassistant.still(settings.ha_base_url, settings.ha_token, entity)
    if found is None:
        return JSONResponse({"detail": "No picture."}, status_code=404,
                            headers=_NO_CACHE)
    return Response(content=found[1], media_type=found[0], headers=_NO_CACHE)


async def _preview_image(url: str, username: str, password: str) -> Response:
    """Fetch a snapshot URL server-side and return the image, or a JSON error."""
    try:
        async with httpx.AsyncClient(timeout=_PREVIEW_TIMEOUT,
                                     follow_redirects=False) as client:
            found = await snapshots.fetch_picture(client, url, username, password)
    except (httpx.HTTPError, httpx.InvalidURL, OSError):
        found = None
    if found:
        return Response(content=found[1], media_type=found[0], headers=_NO_CACHE)
    return JSONResponse(
        {"ok": False, "error": "Could not load a snapshot from that address."})


async def _preview_rtsp(url: str, username: str, password: str) -> Response:
    """Round-trip an RTSP URL through go2rtc and return a real JPEG frame.

    Mirrors ``POST /api/cameras/test``: add a temporary stream, probe it, and
    ask go2rtc for a frame, then always delete the temp stream. Returns the
    frame as an image when go2rtc could decode one, otherwise JSON with the
    resolution (when known) or a clean error.
    """
    src = go2rtc._stream_src(
        {"username": username, "password": password} if username else {"id": "preview"},
        url)
    test_name = f"glancecam_preview_{secrets.token_hex(4)}"
    result = None
    frame = None
    try:
        async with httpx.AsyncClient(timeout=go2rtc._TIMEOUT) as client:
            await client.put(f"{go2rtc._base()}/api/streams",
                             params={"name": test_name, "src": src})
            # Ask for the frame BEFORE probing: go2rtc connects to a camera
            # only when something consumes the stream, and the frame request
            # is that consumer. Even when the JPEG fails (an H265 stream with
            # no ffmpeg on the host) the attempt leaves the producer connected
            # so the probe can still read the codec and resolution.
            try:
                fr = await client.get(f"{go2rtc._base()}/api/frame.jpeg",
                                      params={"src": test_name})
                if fr.status_code == 200 and fr.content:
                    frame = fr.content
            except (httpx.HTTPError, OSError):
                pass
            result = await go2rtc.probe(test_name)
    except (httpx.HTTPError, OSError):
        pass
    finally:
        try:
            async with httpx.AsyncClient(timeout=go2rtc._TIMEOUT) as client:
                await client.delete(f"{go2rtc._base()}/api/streams",
                                    params={"src": test_name})
        except (httpx.HTTPError, OSError):
            pass

    if frame:
        return Response(content=frame, media_type="image/jpeg", headers=_NO_CACHE)
    # A readable stream is a success even without a thumbnail: go2rtc needs
    # ffmpeg on the host to turn an H265 stream into a JPEG, so codec-only
    # results are common and the stream itself is fine.
    if result and (result.get("resolution") or result.get("codec")):
        return JSONResponse({"ok": True, "resolution": result.get("resolution"),
                             "codec": result.get("codec")})
    return JSONResponse(
        {"ok": False, "error": "Could not read a stream from that address."})


@router.post("/preview")
async def preview(request: Request):
    """Preview one candidate URL for a device, SSRF fail-closed.

    An http(s) snapshot URL is fetched and returned as an image; an rtsp:// URL
    is decoded by go2rtc into a JPEG frame. Any other scheme, or an internal or
    unresolvable target, is refused with clean JSON (never a 500). Credentials
    are used only to reach the device and are never returned.
    """
    data = await _payload(request)
    url = (data.get("url") or "").strip()
    if not url:
        return JSONResponse({"ok": False, "error": "Enter a URL to preview."},
                            status_code=400)
    kind = classify_preview_url(url)
    if kind == "unknown":
        return JSONResponse(
            {"ok": False, "error": "That is not a snapshot or RTSP address."},
            status_code=400)
    if netguard.guard_url(url, fail_closed=True):
        return JSONResponse({"ok": False, "error": netguard.BLOCKED_HOST_MESSAGE},
                            status_code=400)
    username, password = await anyio.to_thread.run_sync(lambda: _resolve_creds(data))
    if kind == "image":
        return await _preview_image(url, username, password)
    return await _preview_rtsp(url, username, password)
