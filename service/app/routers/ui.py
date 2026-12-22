"""User-facing pages and the server-side snapshot proxy.

The grid page renders the camera list (public view, no credentials). The
snapshot proxy fetches a still for a camera server-side: from its snapshot URL
(with stored credentials, which a browser <img> could not send), or, failing
that, from go2rtc's frame endpoint. Snapshots are used for paused tiles and as
a fallback while a live stream warms up.
"""
from __future__ import annotations

import logging
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from ..config import settings
from ..services import cameras as store
from ..services import credentials
from ..services import go2rtc
from ..services import netguard
from ..services import snapshots
from ..services.commission import factory, profiles
from ..services.discovery import homeassistant, lanscan
from ..templating import base_context, on_device_screen, templates

_log = logging.getLogger("glancecam.ui")

router = APIRouter(tags=["ui"])

_NO_CACHE = {"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache",
             **snapshots.NOSNIFF}


def _camera_rows() -> list:
    """The camera list with the bits a page shows worked out."""
    rows = []
    for cam in store.list_cameras():
        view = store.public_view(cam)
        view["host"] = store.stream_host(cam) or cam.get("ha_entity") or ""
        view["stream"] = " ".join(
            [p for p in (cam.get("main_codec"), "x".join(
                str(n) for n in cam.get("main_resolution") or [])) if p])
        rows.append(view)
    return rows


def _phone_address(request: Request) -> str:
    """Where a phone opens this device, for someone standing at its screen."""
    if not on_device_screen(request):
        return ""
    nets = lanscan.local_interfaces()
    port = request.url.port
    return f"http://{nets[0][0]}{f':{port}' if port and port != 80 else ''}" if nets else ""


@router.get("/cameras")
async def cameras_page(request: Request):
    ctx = base_context(request, page="cameras")
    ctx["cameras"] = _camera_rows()
    return templates.TemplateResponse(request, "cameras.html", ctx)


@router.get("/cameras/add")
async def camera_add_page(request: Request):
    """Setup for a new camera, or with ``?replace=<id>`` for one that takes a
    saved camera's place."""
    ctx = base_context(request, page="cameras")
    ctx["cameras"] = _camera_rows()
    wanted = request.query_params.get("replace", "")
    ctx["replacing"] = next((c for c in ctx["cameras"] if c["id"] == wanted), None)
    method = request.query_params.get("method", "")
    ctx["method"] = method if method in ("address", "homeassistant") else "network"
    ctx["logins"] = credentials.list_public()
    ctx["ha_base_url"] = settings.ha_base_url
    ctx["ha_token_set"] = bool(settings.ha_token)
    ctx["phone_address"] = _phone_address(request)
    return templates.TemplateResponse(request, "camera_add.html", ctx)


@router.get("/cameras/{camera_id}")
async def camera_page(request: Request, camera_id: str):
    cam = next((c for c in _camera_rows() if c["id"] == camera_id), None)
    if cam is None:
        return RedirectResponse("/cameras", status_code=303)
    ctx = base_context(request, page="cameras")
    ctx["cam"] = cam
    ctx["logins"] = credentials.list_public()
    return templates.TemplateResponse(request, "camera.html", ctx)


def _plain(path: str, template: str, page: str, **extra):
    """A setup page whose script does the rest."""
    async def show(request: Request):
        ctx = base_context(request, page=page)
        ctx.update({key: value(request) for key, value in extra.items()})
        return templates.TemplateResponse(request, template, ctx)
    router.add_api_route(path, show, methods=["GET"], include_in_schema=False)


def _logins(_request: Request) -> list:
    return credentials.list_public()


_plain("/commissioning", "commissioning.html", "commissioning", logins=_logins,
       profiles=lambda _r: profiles.listing(), phone_address=lambda r: _phone_address(r))
_plain("/profiles", "profiles.html", "commissioning", logins=_logins)
_plain("/camera-port", "camera_port.html", "camera-port",
       phone_address=lambda r: _phone_address(r))
_plain("/diagnostics", "diagnostics.html", "diagnostics", logins=_logins,
       cameras=lambda _r: [c for c in _camera_rows() if c["source"] != "homeassistant"])
_plain("/networks", "networks.html", "networks")
_plain("/logins", "logins.html", "logins",
       makers=lambda _r: factory.catalogue())
_plain("/service-log", "service_log.html", "service-log")


@router.get("/layouts")
async def layouts_page(request: Request):
    return templates.TemplateResponse(request, "layouts.html",
                                      base_context(request, page="layouts"))


@router.get("/system")
async def system_page(request: Request):
    return templates.TemplateResponse(request, "system.html",
                                      base_context(request, page="system"))


def _render_grid(request: Request):
    ctx = base_context(request)
    ctx["cameras"] = [store.public_view(c) for c in store.list_cameras()]
    return templates.TemplateResponse(request, "index.html", ctx)


@router.get("/")
async def index(request: Request):
    return _render_grid(request)


@router.get("/display")
async def display(request: Request):
    # Alias of the grid, kept as a distinct path so a kiosk can be pointed at a
    # stable URL that never redirects.
    return _render_grid(request)


@router.get("/cam/{camera_id}/snapshot")
async def snapshot(camera_id: str):
    """A single still for a camera, fetched server-side."""
    camera = store.get(camera_id)
    if camera is None:
        return JSONResponse({"detail": "No such camera."}, status_code=404)

    snap_url = (camera.get("snapshot_url") or "").strip()
    verify = not camera.get("allow_self_signed", False)
    if snap_url:
        # Saved camera: fail OPEN on an unresolvable host (a DNS hiccup should
        # not blank a real camera), but still refuse a resolved internal target.
        if not netguard.guard_url(snap_url, fail_closed=False):
            try:
                async with httpx.AsyncClient(timeout=8.0, verify=verify,
                                             follow_redirects=False) as client:
                    found = await snapshots.fetch_picture(
                        client, snap_url, camera.get("username") or "",
                        camera.get("password") or "")
                    if found:
                        return Response(content=found[1], media_type=found[0],
                                        headers=_NO_CACHE)
            except (httpx.HTTPError, httpx.InvalidURL, OSError) as exc:
                _log.debug("snapshot fetch failed for %s: %s", camera_id,
                           exc.__class__.__name__)

    if camera.get("source") == "homeassistant":
        found = await homeassistant.still(settings.ha_base_url, settings.ha_token,
                                          camera.get("ha_entity") or "")
        if found:
            return Response(content=found[1], media_type=found[0], headers=_NO_CACHE)

    # Fall back to a go2rtc frame from the sub stream, then the main stream.
    for suffix in ("sub", "main"):
        if not camera.get(f"{suffix}_url"):
            continue
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                status, body = await snapshots.fetch(
                    client, f"{go2rtc._base()}/api/frame.jpeg?"
                            + urlencode({"src": f"{camera_id}_{suffix}"}))
                if status == 200 and body:
                    return Response(content=body, media_type="image/jpeg",
                                    headers=_NO_CACHE)
        except (httpx.HTTPError, OSError) as exc:
            _log.debug("go2rtc frame failed for %s_%s: %s", camera_id, suffix, exc)

    return JSONResponse({"detail": "No snapshot available."}, status_code=404,
                        headers=_NO_CACHE)


def _strip_credentials(url: str) -> str:
    """A URL with any login it carries removed or masked, for safe display."""
    if not url:
        return ""
    return store.mask_url(url, drop_userinfo=True)


@router.get("/cam/{camera_id}/diag")
async def diag(camera_id: str):
    """Troubleshooting JSON for one camera. Never includes secrets."""
    camera = store.get(camera_id)
    if camera is None:
        return JSONResponse({"detail": "No such camera."}, status_code=404)

    snap_url = (camera.get("snapshot_url") or "").strip()
    snapshot_ok = None
    if snap_url and not netguard.guard_url(snap_url, fail_closed=False):
        try:
            async with httpx.AsyncClient(
                    timeout=8.0, verify=not camera.get("allow_self_signed", False),
                    follow_redirects=False) as client:
                snapshot_ok = await snapshots.fetch_picture(
                    client, snap_url, camera.get("username") or "",
                    camera.get("password") or "") is not None
        except (httpx.HTTPError, httpx.InvalidURL, OSError):
            snapshot_ok = False

    return {
        "id": camera_id,
        "name": camera.get("name"),
        "source": camera.get("source"),
        "main_url": _strip_credentials(camera.get("main_url") or ""),
        "sub_url": _strip_credentials(camera.get("sub_url") or ""),
        "snapshot_url": _strip_credentials(snap_url),
        "has_credentials": bool(camera.get("username") or camera.get("password")),
        "go2rtc_main": await go2rtc.probe(f"{camera_id}_main"),
        "go2rtc_sub": await go2rtc.probe(f"{camera_id}_sub"),
        "snapshot_ok": snapshot_ok,
    }
