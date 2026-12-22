"""Work out how to view one camera from its address and login.

Asks the camera itself first (ONVIF, then Reolink's API), because that gives
the exact stream addresses, the model and every channel of a recorder. Only
when neither answers are the common stream paths tried. A rejected login ends
the attempt: cameras lock an account after a handful of wrong passwords, so one
"no" is never followed by more guesses.
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import urlsplit

from . import lanscan, neighbors, onvif, reolink, rtsp, streampaths

_REJECTED = rtsp.MESSAGES[rtsp.LOGIN]
# Brands whose stream path is theirs alone. Others share theirs ("/stream1").
_TELLING_PATHS = ("reolink", "hikvision", "dahua", "axis")
_NEEDS_LOGIN = "This camera needs its username and password."


def clean_host(text: str) -> str:
    """The bare host from an address typed or pasted in any form."""
    text = (text or "").strip()
    try:
        host = urlsplit(text if "://" in text else f"//{text}").hostname or ""
    except ValueError:
        return ""
    return host if len(host) <= 253 else ""


def _channel(source: str, /, **fields) -> dict:
    base = {"source": source, "name": "", "main_url": None, "sub_url": None,
            "snapshot_url": None, "main_resolution": None, "sub_resolution": None,
            "main_codec": None, "sub_codec": None}
    return {**base, **{k: v for k, v in fields.items() if k in base}, "source": source}


def _fail(error: str, auth: bool = False) -> dict:
    return {"ok": False, "auth": auth, "error": error}


def _done(channels: list, brand: str = "", model: str = "", mac: str = "") -> dict:
    title = " ".join(dict.fromkeys(p for p in (brand, model) if p))[:80]
    for number, channel in enumerate(channels, 1):
        if not channel["name"]:
            base = title or "Camera"
            channel["name"] = f"{base} {number}" if len(channels) > 1 else base
    return {"ok": True, "auth": False, "error": "", "brand": brand, "model": model,
            "mac": mac, "channels": channels}


def common_paths(host: str, username: str, password: str,
                 hint: Optional[str], describe=rtsp.describe) -> dict:
    """The first common stream path that answers, or the reason none did."""
    seen = set()
    for cand in streampaths.candidate_urls(host, hint):
        url = cand["main_url"]
        port = urlsplit(url).port
        if (port, "silent") in seen or url in seen:
            continue
        seen.add(url)
        got = describe(url, username, password)
        if got["status"] == rtsp.SILENT:
            seen.add((port, "silent"))  # nothing listens there: skip its other paths
            continue
        if got["status"] == rtsp.LOGIN:
            return _fail(_REJECTED if username else _NEEDS_LOGIN, auth=True)
        if got["status"] == rtsp.OK:
            channel = _channel("manual", main_url=url, main_codec=got["codec"])
            if cand.get("sub_url"):
                sub = describe(cand["sub_url"], username, password)
                if sub["status"] == rtsp.OK:
                    channel.update(sub_url=cand["sub_url"], sub_codec=sub["codec"])
            brand = cand["label"] if cand["brand"] in _TELLING_PATHS else ""
            return {**_done([channel], brand), "guessed": True}
    if (554, "silent") in seen:
        return _fail("The camera offers no stream on the usual port. Turn on RTSP "
                     "or ONVIF in the camera's own app, then try again.")
    return _fail("The camera answers, but none of the common stream addresses "
                 "worked. Add it by stream address instead.")


def identify(host: str, username: str = "", password: str = "",
             hint: str = "") -> dict:
    """Return ``{ok, auth, error, brand, model, mac, channels}`` for one device.

    ``auth`` is True when the login is what stopped it. The caller checks the
    host with the SSRF guard first. Never returns the login.
    """
    ports = lanscan._open_ports(host, 1.5)
    mac = neighbors.mac_of(host)
    maker = neighbors.camera_maker(mac)
    if not ports:
        return _fail("Nothing answered at that address. Check that the camera is "
                     "switched on and connected.")
    brand = (hint or maker or streampaths.likely_brand(ports) or "").lower()

    xaddr = onvif.find_service(host, [p for p in lanscan.ONVIF_PORTS if p in ports], 3.0)
    if xaddr:
        found = onvif.get_device(xaddr, username, password)
        if found["ok"]:
            device = found["device"]
            return _done([_channel("onvif", **c) for c in found["channels"]],
                         maker or device.get("manufacturer", ""),
                         device.get("model", ""), mac)
        if found["auth"]:
            return _fail(found["error"], auth=True)

    if "reolink" in brand:
        if not username:
            return _fail(_NEEDS_LOGIN, auth=True)
        found = reolink.probe(host, username, password)
        if found.get("ok"):
            model = str((found.get("device") or {}).get("model") or "")
            return _done([_channel("reolink", **p) for p in found["proposals"]],
                         "Reolink", model, mac)
        if found.get("auth"):
            return _fail(_REJECTED, auth=True)

    result = common_paths(host, username, password, brand or None)
    if result["ok"]:
        result["mac"] = mac
        if maker and not hint:
            result["brand"] = maker
    return result
