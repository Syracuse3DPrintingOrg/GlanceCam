"""The service tools: networks, commissioning, the camera port, diagnostics and
the service log.

Everything here can log in to a camera or change one, so reads are behind the
settings password as well (main.py), requests must come by a name that belongs
to this network (requestguard.py), and a camera is only ever reached on a
private address. No response carries a password.
"""
from __future__ import annotations

import ipaddress
from concurrent.futures import ThreadPoolExecutor

import anyio
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from ..services import (cameraport, cameras, credentials, netguard, networks, servicelog)
from ..services.commission import assess, factory, known, profiles, run, signin
from ..services.commission.base import SetupError
from ..services.diagnostics import checks
from ..services.discovery import jobs, lanscan
from ..services.discovery.identify import clean_host
from ..services.discovery.search import host_ip
from ..services.relay import PORT as RELAY_PORT
from ..services.relay import relay
from ..templating import _LOOPBACK, sign_in, signed_in

router = APIRouter(prefix="/api", tags=["service"])

MAX_BATCH = 32
_AT_ONCE = 4


async def _payload(request: Request) -> dict:
    try:
        data = await request.json()
    except ValueError:
        data = dict(await request.form())
    return data if isinstance(data, dict) else {}


def _no(text: str, status: int = 400, **more) -> JSONResponse:
    return JSONResponse({"detail": text, **more}, status_code=status)


def _client(request: Request) -> str:
    return request.client.host if request.client else ""


def _target(text) -> str:
    """A camera's address from a request. Raises ValueError for the reader."""
    host = clean_host(str(text or ""))
    if not host:
        raise ValueError("Enter the camera's address.")
    if netguard.is_blocked_fetch_host(host, fail_closed=True):
        raise ValueError(netguard.BLOCKED_HOST_MESSAGE)
    ip = host_ip(host)
    if not ip or not lanscan._searchable(ipaddress.ip_network(f"{ip}/32")):
        raise ValueError("The service tools work on cameras at private addresses only.")
    return ip


def _job(kind: str, job_id: str):
    found = jobs.public(jobs.get(job_id, kind))
    return found if found else _no("That job has expired. Run it again.", 404)


def _start(fn, kind: str):
    try:
        return {"job_id": jobs.start(fn, kind)}
    except jobs.JobBusy as exc:
        return _no(str(exc), 409, job_id=jobs.running(kind))


# --- networks ----------------------------------------------------------------

@router.get("/networks")
async def network_list(request: Request):
    return await anyio.to_thread.run_sync(lambda: networks.listing(_client(request)))


@router.post("/networks")
async def network_add(request: Request):
    data = await _payload(request)
    try:
        return networks.add(data.get("cidr"), str(data.get("name") or ""))
    except ValueError as exc:
        return _no(str(exc))


@router.patch("/networks")
async def network_change(request: Request):
    data = await _payload(request)
    search = data.get("search")
    try:
        return networks.change(data.get("cidr"), data.get("name"),
                               None if search is None else bool(search))
    except ValueError as exc:
        return _no(str(exc))


@router.delete("/networks")
async def network_remove(cidr: str):
    return {"ok": True} if networks.remove(cidr) else _no("That network is not saved.", 404)


@router.post("/networks/find")
async def network_find(request: Request):
    """Look for networks this device can reach. Returns ``{job_id}``."""
    client = _client(request)

    def work(report):
        listed = networks.listing(client)
        return {"found": networks.find([r["cidr"] for r in listed], report)}
    return _start(work, "networks")


@router.get("/networks/find/{job_id}")
async def network_found(job_id: str):
    return _job("networks", job_id)


# --- factory logins ----------------------------------------------------------

@router.get("/service/factory-logins")
async def factory_logins():
    return {"makers": factory.catalogue(), "added": factory.additions()}


@router.post("/service/factory-logins")
async def factory_add(request: Request):
    data = await _payload(request)
    try:
        return factory.add(data.get("maker"), data.get("username"), data.get("password"))
    except ValueError as exc:
        return _no(str(exc))


@router.delete("/service/factory-logins/{login_id}")
async def factory_remove(login_id: str):
    return {"ok": True} if factory.remove(login_id) else _no("No such login.", 404)


# --- profiles ----------------------------------------------------------------

@router.get("/service/profiles")
async def profile_list():
    return profiles.listing()


@router.post("/service/profiles")
async def profile_add(request: Request):
    try:
        return profiles.save(await _payload(request))
    except ValueError as exc:
        return _no(str(exc))


@router.put("/service/profiles/{profile_id}")
async def profile_change(profile_id: str, request: Request):
    try:
        return profiles.save(await _payload(request), profile_id)
    except ValueError as exc:
        return _no(str(exc))


@router.delete("/service/profiles/{profile_id}")
async def profile_remove(profile_id: str):
    return {"ok": True} if profiles.remove(profile_id) else _no("No such profile.", 404)


# --- commissioning -----------------------------------------------------------

@router.post("/service/assess")
async def assess_camera(request: Request):
    """What one device says about itself without a login."""
    data = await _payload(request)

    def work():
        host = _target(data.get("host"))
        found = assess.look(host, str(data.get("maker") or "")[:60])
        return {**found, "address": cameraport.shown_address(host),
                "factory": len(factory.logins(found["maker"], found["state"] == assess.READY))}
    try:
        return await anyio.to_thread.run_sync(work)
    except ValueError as exc:
        return _no(str(exc))


def _login(data: dict) -> dict:
    """The current login from a request: factory, a saved one, or typed."""
    if data.get("login") == signin.FACTORY:
        return {"how": signin.FACTORY}
    found = credentials.resolve(str(data.get("credential_id") or ""))
    username, password = found or (str(data.get("username") or "")[:256],
                                   str(data.get("password") or "")[:256])
    return {"how": signin.GIVEN, "username": username, "password": password}


@router.post("/service/commission")
async def commission(request: Request):
    """Apply a profile to one or several cameras. Returns ``{job_id}``.

    ``cameras`` is ``[{host, name, address, maker}]``. With fixed addresses, the
    ones left empty are filled in order from the profile's first one.
    """
    data = await _payload(request)
    profile = profiles.get(str(data.get("profile_id") or ""))
    if profile is None:
        return _no("Choose a profile.")
    try:
        # What it was checked for when it was saved may have changed since.
        profile = {**profiles.check(profile), "id": profile["id"]}
    except ValueError as exc:
        return _no(f"{profile['name']}: {exc}")
    wanted = [c for c in data.get("cameras") or [] if isinstance(c, dict)]
    if not 1 <= len(wanted) <= MAX_BATCH:
        return _no(f"Choose between 1 and {MAX_BATCH} cameras.")

    def prepare() -> list:
        targets = []
        for item in wanted:
            target = {"host": _target(item.get("host")), "name": str(item.get("name") or ""),
                      "maker": str(item.get("maker") or ""), "address": ""}
            if profile["addressing"] == "static" and item.get("address"):
                target["address"] = str(ipaddress.IPv4Address(str(item["address"]).strip()))
            targets.append(target)
        if len({t["host"] for t in targets}) != len(targets):
            raise ValueError("A camera is listed twice.")
        if profile["addressing"] == "static":
            net = ipaddress.ip_network(f"{profile['first']}/{profile['prefix']}", strict=False)
            given = [t["address"] for t in targets if t["address"]]
            if len(set(given)) != len(given):
                raise ValueError("Two cameras would get the same address.")
            if any(ipaddress.ip_address(a) not in net for a in given):
                raise ValueError(f"The addresses have to be in {net}.")
            missing = [t for t in targets if not t["address"]]
            free = iter([a for a in run.static_addresses(profile, len(missing) + len(given))
                         if a not in given])
            for target in missing:
                target["address"] = next(free)
        return targets
    try:
        targets = await anyio.to_thread.run_sync(prepare)
    except ipaddress.AddressValueError:
        return _no("One of the new addresses is not valid.")
    except ValueError as exc:
        return _no(str(exc))
    login = _login(data)

    def work(report):
        runs: list = []

        def tell() -> None:
            finished = sum(1 for r in runs if r.result)
            report(finished, len(runs), [r.view() for r in runs])
        runs.extend(run.Run(t, login, profile, tell) for t in targets)
        tell()
        # Two cameras at one address would answer in turn, and an address is
        # only checked for being free by the camera that takes it: a few at once.
        with ThreadPoolExecutor(max_workers=_AT_ONCE) as pool:
            list(pool.map(lambda r: r.go(), runs))
        return [r.view() for r in runs]
    return _start(work, "commission")


@router.get("/service/commission/{job_id}")
async def commission_status(job_id: str):
    job = _job("commission", job_id)
    if isinstance(job, dict) and job["status"] == "done":
        await _sync_new([v["camera_id"] for v in job["results"] or [] if v.get("camera_id")])
    return job


_synced: set = set()


async def _sync_new(ids: list) -> None:
    """Hand cameras that a run added to the stream engine, once."""
    from ..services import go2rtc
    for camera_id in ids:
        camera = cameras.get(camera_id)
        if camera and camera_id not in _synced:
            _synced.add(camera_id)
            mac = camera.get("mac")
            # A recorder's other channels were added in the same run.
            for cam in cameras.list_cameras():
                if cam["id"] == camera_id or (mac and cam.get("mac") == mac):
                    await go2rtc.sync_camera(cam)


# --- diagnostics -------------------------------------------------------------

def _diagnosis(data: dict) -> dict:
    """The arguments of a diagnosis from a request."""
    saved = cameras.get(str(data.get("camera_id") or ""))
    if saved:
        there = cameras.stream_host(saved)
        # In for repair: a saved camera on the camera port is asked there.
        host = cameraport.stand_in_for(saved.get("mac") or "") or _target(there)
        streams = [(label, saved[key]) for label, key in (
            ("Main stream", "main_url"), ("Sub stream", "sub_url")) if saved.get(key)]
        if cameraport.is_stand_in(host):
            streams = [(label, cameras.with_host(url, there, host)) for label, url in streams]
        return {"host": host, "username": saved.get("username") or "",
                "password": saved.get("password") or "", "streams": streams, "saved": saved,
                "self_signed": bool(saved.get("allow_self_signed"))}
    host = _target(data.get("host"))
    login = known.login_for(data.get("log_id"), host)
    if login is None:
        given = _login(data)
        login = (given.get("username", ""), given.get("password", ""))
    return {"host": host, "username": login[0], "password": login[1],
            "self_signed": data.get("self_signed") is True}


@router.post("/service/diagnose")
async def diagnose(request: Request):
    data = await _payload(request)
    try:
        args = await anyio.to_thread.run_sync(lambda: _diagnosis(data))
    except ValueError as exc:
        return _no(str(exc))
    wants_factory = data.get("try_factory") is True

    def work(report):
        result = checks.run(**args, try_factory=wants_factory, report=report)
        problems = "; ".join(f"{x['label']}: {x['found']}" for x in result["lines"]
                             if x["status"] == checks.FAIL)
        servicelog.add("Diagnosed", {"ok": "No problems", "warn": "To check",
                                     "fail": "Problems"}[result["result"]],
                       name=(args.get("saved") or {}).get("name", ""), notes=problems,
                       **{k: result[k] for k in ("address", "maker", "model", "serial",
                                                 "firmware", "mac")})
        return {**result, "text": checks.as_text(result)}
    return _start(work, "diagnose")


@router.get("/service/diagnose/{job_id}")
async def diagnose_status(job_id: str):
    return _job("diagnose", job_id)


@router.post("/service/restart")
async def restart(request: Request):
    """Restart one camera with its login."""
    data = await _payload(request)

    def work() -> dict:
        args = _diagnosis(data)
        found = assess.look(args["host"])
        if not found["ports"]:
            raise SetupError("Nothing answered at that address.")
        driver, info, _words = signin.sign_in(found, signin.GIVEN, args["username"],
                                              args["password"], args["self_signed"])
        try:
            driver.restart()
        finally:
            driver.close()
        servicelog.add("Restarted", "Complete", address=cameraport.shown_address(args["host"]),
                       name=(args.get("saved") or {}).get("name", ""), mac=found["mac"],
                       maker=info.get("maker"), model=info.get("model"),
                       serial=info.get("serial"), firmware=info.get("firmware"))
        return {"ok": True}
    try:
        return await anyio.to_thread.run_sync(work)
    except (ValueError, SetupError) as exc:
        return _no(str(exc))


# --- service log -------------------------------------------------------------

@router.get("/service/log")
async def log_list(q: str = ""):
    return [{k: v for k, v in r.items() if k not in ("login_id",)}
            for r in servicelog.entries(q[:200])[:500]]


@router.get("/service/log.csv")
async def log_csv(q: str = ""):
    return Response(servicelog.to_csv(servicelog.entries(q[:200])), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="service-log.csv"',
                             "Cache-Control": "no-store"})


@router.delete("/service/log/{entry_id}")
async def log_remove(entry_id: str):
    return {"ok": True} if servicelog.remove(entry_id) else _no("No such entry.", 404)


# --- the camera port ---------------------------------------------------------

@router.get("/camera-port")
async def port_status(request: Request):
    found = await anyio.to_thread.run_sync(cameraport.status)
    found["here"] = cameraport.serving_address(found["ports"], _served_at(request))
    session = found.get("session")
    if session:
        from ..services.discovery import neighbors
        for device in session.get("devices") or []:
            device["maker"] = neighbors.camera_maker(device["mac"])
            done = servicelog.last_for(device["mac"])
            device["commissioned"] = (done or {}).get("name") or bool(done)
    found["page"] = {"open": relay.active, "camera": relay.target[0] if relay.active else ""}
    return found


def _served_at(request: Request) -> str:
    """This device's own address that the request came in on."""
    if _client(request) in _LOOPBACK:
        return ""
    return str((request.scope.get("server") or ("",))[0] or "")


@router.post("/camera-port/start")
async def port_start(request: Request):
    data = await _payload(request)
    name = str(data.get("port") or "")

    def work() -> dict:
        found = cameraport.status()
        if not found["available"]:
            raise cameraport.PortError("This device has no camera port service.", "helper")
        if name == cameraport.serving_address(found["ports"], _served_at(request)):
            raise cameraport.PortError(
                "You are connected to GlanceCam through this port, so setting it aside would cut "
                "you off. Use this device's own screen, or connect over Wi-Fi or another port.",
                "here")
        return cameraport.ask({"cmd": "start", "port": name, "force": data.get("force") is True})
    try:
        return await anyio.to_thread.run_sync(work)
    except cameraport.PortError as exc:
        return _no(str(exc), 409, code=exc.code)


@router.post("/camera-port/stop")
async def port_stop(request: Request):
    was_in = signed_in(request)
    await relay.close()
    if was_in:
        sign_in(request)  # closing a page ended every sign-in but this one's
    try:
        return await anyio.to_thread.run_sync(lambda: cameraport.ask({"cmd": "stop"}))
    except cameraport.PortError as exc:
        return _no(str(exc), 409)


@router.post("/camera-port/search")
async def port_search():
    try:
        return await anyio.to_thread.run_sync(lambda: cameraport.ask({"cmd": "search"}))
    except cameraport.PortError as exc:
        return _no(str(exc), 409)


@router.post("/camera-port/page")
async def port_page(request: Request):
    """Open the camera's own web page to the browser that asks."""
    data = await _payload(request)
    host = str(data.get("host") or "")
    if not await anyio.to_thread.run_sync(lambda: cameraport.device(host)):
        return _no("That camera is no longer on the camera port.", 404)
    client = _client(request)
    if client in _LOOPBACK:
        return _no("Open this page from a phone or computer: the camera's own page needs a "
                   "keyboard and a larger screen.")

    def which() -> int:
        ports = lanscan._open_ports(host, 2.0)
        if 80 not in ports:
            return 443 if 443 in ports else 0
        try:
            got = httpx.get(f"http://{host}/", timeout=4, trust_env=False, follow_redirects=False)
        except httpx.HTTPError:
            return 80
        to_tls = got.headers.get("location", "").startswith("https:")
        return 443 if to_tls and 443 in ports else 80
    port = await anyio.to_thread.run_sync(which)
    if not port:
        return _no("This camera has no web page.")
    was_in = signed_in(request)
    try:
        await relay.open(host, port, client)
    except OSError:
        return _no(f"Port {RELAY_PORT} on this device is in use by something else.", 409)
    if was_in:
        sign_in(request)  # a page opened before this one was closed
    name = request.url.hostname or ""
    name = f"[{name}]" if ":" in name else name
    return {"url": f"{'https' if port == 443 else 'http'}://{name}:{RELAY_PORT}/"}
