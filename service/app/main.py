"""GlanceCam FastAPI app: middleware, routers, the go2rtc reverse proxy.

Middleware note (Starlette runs the LAST-ADDED middleware OUTERMOST): the
optional settings-auth gate is registered with @app.middleware BEFORE
SessionMiddleware is added, so the session layer wraps it and ``request.session``
is available inside the gate. Registration order is the reverse of execution
order.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.websockets import WebSocketDisconnect

from .config import APP_VERSION, settings
from .services.relay import relay
from .statefile import tighten_data_files
from . import requestguard
from .templating import end_sign_ins, is_setup_page, signed_in
from .routers import (cameras, credentials, discovery, events, layouts, service,
                      settings as settings_router, system, ui)

_log = logging.getLogger("glancecam.main")
# httpx logs each request's full address, and some cameras take their login in it.
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    settings.reload()
    tighten_data_files(settings.data_dir)
    # Fire-and-forget: push the saved cameras into go2rtc's stream table so a
    # fresh go2rtc container comes up already populated. Never block startup on
    # go2rtc being reachable yet.
    async def _sync():
        try:
            from .services import cameras as store
            from .services import go2rtc
            await go2rtc.sync_all(store.list_cameras())
            # Then lazily learn each stream's codec/resolution and store it, so
            # the grid knows (for example) which cameras are H265 before anyone
            # taps them to fullscreen. Give go2rtc a moment to connect the
            # streams it was just handed; a stream it cannot describe yet simply
            # keeps its stored value.
            await asyncio.sleep(5)
            await go2rtc.backfill_all(store.list_cameras())
        except Exception as exc:  # noqa: BLE001 - startup must survive a go2rtc miss
            _log.debug("initial go2rtc sync skipped: %s", exc)

    asyncio.create_task(_sync())
    yield
    await relay.close()


relay.after = end_sign_ins

app = FastAPI(title="GlanceCam", version=APP_VERSION, lifespan=_lifespan)

_STATIC_DIR = Path(__file__).resolve().parent / "static"


# --- Settings auth gate ------------------------------------------------------
# Registered first (runs INNERMOST) so the session layer added below wraps it.
# When a settings password is set, this gates the setup pages, camera discovery
# and every mutating method on /api/* behind a session login. The live grid, the
# stream proxy, and static assets stay open (the device is never locked, only
# its settings).
_LOGIN_EXEMPT = {"/api/login", "/api/logout"}
# Read as well as written behind the password: they say what is on the network
# and which logins exist.
_SERVICE_PATHS = ("/api/service/", "/api/networks", "/api/camera-port")
_GATED_PATHS = ("/api/discovery/", "/api/credentials", *_SERVICE_PATHS)
_READS = ("GET", "HEAD", "OPTIONS")


def _needs_settings_auth(request: Request) -> bool:
    path = request.url.path
    if path in _LOGIN_EXEMPT:
        return False
    if is_setup_page(path) or path.startswith(_GATED_PATHS):
        return True
    if path.startswith("/api/") and request.method not in _READS:
        return True
    return False


@app.middleware("http")
async def require_settings_auth(request: Request, call_next):
    if not settings.settings_password:
        return await call_next(request)
    # The local kiosk (loopback) is always trusted.
    if request.client and request.client.host in ("127.0.0.1", "::1"):
        return await call_next(request)
    if not _needs_settings_auth(request):
        return await call_next(request)
    if signed_in(request):
        return await call_next(request)
    if is_setup_page(request.url.path):
        return RedirectResponse(f"/login?next={request.url.path}", status_code=303)
    return JSONResponse({"detail": "The settings password is required."},
                        status_code=401)


# Session cookie (30 days). Added LAST so it runs OUTERMOST and request.session
# is populated before the auth gate above runs.
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key,
                   max_age=60 * 60 * 24 * 30)


# --- Whose request is it -----------------------------------------------------
# Added after the session layer, so it runs before everything else: a request
# another website sent is refused before a session is even read.
@app.middleware("http")
async def refuse_foreign_requests(request: Request, call_next):
    path, host = request.url.path, request.headers.get("host", "")
    if path.startswith("/api/") and request.method not in _READS:
        if not requestguard.same_origin(request.headers.get("origin", ""), host,
                                        request.headers.get("sec-fetch-site", "")):
            return JSONResponse({"detail": requestguard.WRONG_ORIGIN}, status_code=403)
    if path.startswith(_SERVICE_PATHS) and not requestguard.local_name(host):
        return JSONResponse({"detail": requestguard.WRONG_NAME}, status_code=403)
    return await call_next(request)


# --- Routers -----------------------------------------------------------------
app.include_router(ui.router)
app.include_router(cameras.router)
app.include_router(settings_router.router)
app.include_router(system.router)
app.include_router(discovery.router)
app.include_router(credentials.router)
app.include_router(layouts.router)
app.include_router(events.router)
app.include_router(service.router)


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse(_STATIC_DIR / "favicon.ico")


app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


# --- go2rtc reverse proxy ----------------------------------------------------
# Browsers only ever talk to the app's own origin for streams; the app forwards
# to go2rtc. This keeps one port facing the LAN and lets the settings password
# gate stream access later if needed.

def _go2rtc_ws_base() -> str:
    base = settings.go2rtc_url.rstrip("/")
    if base.startswith("https://"):
        return "wss://" + base[len("https://"):]
    if base.startswith("http://"):
        return "ws://" + base[len("http://"):]
    return base


def _proxied_stream_name(values: list[str]) -> str | None:
    """The one go2rtc stream a proxied request may name, or None to refuse it.

    The proxy never forwards a browser's query as it came: it accepts exactly
    one ``src`` naming the main or sub stream of a saved camera and sends go2rtc
    that name alone. Keep this a lookup against the camera store, never a
    pattern match on the name.
    """
    if len(values) != 1:
        return None
    name = values[0]
    camera_id, sep, suffix = name.rpartition("_")
    if not sep or suffix not in ("main", "sub") or not camera_id:
        return None
    from .services import cameras as store
    if store.get(camera_id) is None:
        return None
    return name


@app.websocket("/go2rtc/api/ws")
async def go2rtc_ws(client_ws: WebSocket):
    """Bridge a browser WebSocket to go2rtc's /api/ws, relaying both ways.

    go2rtc's video-stream element opens this socket to negotiate WebRTC/MSE. We
    relay text and binary frames verbatim in both directions until either side
    closes.
    """
    stream = _proxied_stream_name(client_ws.query_params.getlist("src"))
    if stream is None:
        await client_ws.close(code=1008)
        return
    await client_ws.accept()
    import websockets

    upstream_url = f"{_go2rtc_ws_base()}/api/ws?{urlencode({'src': stream})}"

    try:
        async with websockets.connect(upstream_url, max_size=None) as upstream:
            async def client_to_upstream():
                try:
                    while True:
                        msg = await client_ws.receive()
                        if msg.get("type") == "websocket.disconnect":
                            break
                        if msg.get("text") is not None:
                            await upstream.send(msg["text"])
                        elif msg.get("bytes") is not None:
                            await upstream.send(msg["bytes"])
                except (WebSocketDisconnect, RuntimeError):
                    pass

            # Media frames outpace a slow tab (a busy Pi kiosk, a throttled
            # background tab). Relaying them all makes the picture drift
            # further and further behind live, so binary media queues in a
            # small buffer and the backlog is dropped when it fills: the
            # video freezes for a moment and then catches up at the next
            # keyframe, which is what a glance viewer wants. Text frames are
            # signaling and are never dropped. The first binary frames carry
            # the MSE init segment, so a handful are always let through.
            queue: asyncio.Queue = asyncio.Queue(maxsize=48)
            _DROP_MARK = object()

            async def upstream_to_queue():
                try:
                    async for message in upstream:
                        if isinstance(message, (bytes, bytearray)):
                            if queue.full():
                                try:
                                    while True:
                                        queue.get_nowait()
                                except asyncio.QueueEmpty:
                                    pass
                            await queue.put(bytes(message))
                        else:
                            await queue.put(message)
                except Exception:  # noqa: BLE001 - upstream close ends the relay
                    pass
                await queue.put(_DROP_MARK)

            async def queue_to_client():
                try:
                    while True:
                        message = await queue.get()
                        if message is _DROP_MARK:
                            break
                        if isinstance(message, bytes):
                            await client_ws.send_bytes(message)
                        else:
                            await client_ws.send_text(message)
                except Exception:  # noqa: BLE001 - client close ends the relay
                    pass

            await asyncio.gather(client_to_upstream(), upstream_to_queue(),
                                 queue_to_client())
    except Exception as exc:  # noqa: BLE001 - a proxy failure just closes the socket
        _log.debug("go2rtc ws proxy error: %s", exc)
    finally:
        try:
            await client_ws.close()
        except RuntimeError:
            pass


# Only the media endpoints a browser tile needs are proxied. go2rtc's control
# API (api/config, api/streams, ...) lists every stream's source URL WITH the
# camera's RTSP credentials embedded, so exposing it here would hand any LAN
# client every camera password and hollow out the settings password. Live
# playback negotiates over the separate /go2rtc/api/ws handler; this HTTP path
# is only the JPEG/MJPEG fallback. Keep this an allowlist, never a denylist.
_GO2RTC_HTTP_ALLOWED = frozenset({"api/frame.jpeg", "api/stream.mjpeg"})


@app.api_route("/go2rtc/{path:path}", methods=["GET"])
async def go2rtc_http(path: str, request: Request):
    """Proxy the go2rtc JPEG/MJPEG frame endpoints only (see the allowlist)."""
    if path not in _GO2RTC_HTTP_ALLOWED:
        return JSONResponse({"detail": "Not found."}, status_code=404)
    stream = _proxied_stream_name(request.query_params.getlist("src"))
    if stream is None:
        return JSONResponse({"detail": "Not found."}, status_code=404)
    target = f"{settings.go2rtc_url.rstrip('/')}/{path}?{urlencode({'src': stream})}"
    body = await request.body()
    # Drop hop-by-hop headers and the browser's own credentials for this app
    # (go2rtc has no use for the session cookie); forward the rest.
    headers = {k: v for k, v in request.headers.items()
               if k.lower() not in ("host", "connection", "content-length",
                                    "cookie", "authorization")}

    client = httpx.AsyncClient(timeout=None)
    try:
        upstream_req = client.build_request(request.method, target,
                                            headers=headers, content=body)
        upstream = await client.send(upstream_req, stream=True)
    except (httpx.HTTPError, OSError) as exc:
        await client.aclose()
        return JSONResponse({"detail": f"go2rtc is unreachable: {exc}"},
                            status_code=502)

    async def body_iter():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    resp_headers = {k: v for k, v in upstream.headers.items()
                    if k.lower() not in ("content-length", "transfer-encoding",
                                         "connection")}
    return StreamingResponse(body_iter(), status_code=upstream.status_code,
                             headers=resp_headers,
                             media_type=upstream.headers.get("content-type"))


# --- Health ------------------------------------------------------------------
@app.get("/health")
async def health():
    from .services import go2rtc
    return {
        "status": "ok",
        "app": "glancecam",
        "version": APP_VERSION,
        "go2rtc": "ok" if await go2rtc.healthy() else "error",
    }
