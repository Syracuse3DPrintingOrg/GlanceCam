"""What a camera says about itself before anyone logs in.

Three makers' cameras, and the many brands built on them, answer a question
about their setup state to anyone. That tells the maker from the camera itself
rather than from its label, and tells a camera waiting for its first password
from one that has been set up. No login is sent here, so nothing is counted
against the camera.
"""
from __future__ import annotations

import re

import httpx

from .. import cameraport
from ..discovery import lanscan, neighbors, onvif, streampaths
from . import axis_driver, dahua_driver

NEW, READY = "new", "ready"


def mac_of(host: str) -> str:
    return cameraport.device(host).get("mac") or neighbors.mac_of(host)


def family(maker: str) -> str:
    """Which driver speaks to this maker's cameras: "" is ONVIF. Pure."""
    low = (maker or "").lower()
    for name, words in (("hikvision", ("hikvision", "annke", "hilook", "hiwatch", "ezviz")),
                        ("dahua", ("dahua", "amcrest", "lorex", "imou", "intelbras")),
                        ("axis", ("axis",)), ("reolink", ("reolink",))):
        if any(w in low.split() or (len(w) > 4 and w in low) for w in words):
            return name
    return ""


def _base(host: str, ports: list) -> str:
    for port in (80, 8080, 8000, 88):
        if port in ports:
            return f"http://{host}" + (f":{port}" if port != 80 else "")
    return f"https://{host}" if 443 in ports else ""


def ask(host: str, ports: list, maker: str = "", client: httpx.Client | None = None) -> dict:
    """``{family, state, maker, model, serial, firmware, policy}``, each "" when
    the camera does not say. The certificate is not checked: nothing secret is
    sent and nothing that comes back is trusted with more than a label."""
    out = {"family": family(maker), "state": "", "maker": maker, "model": "", "serial": "",
           "firmware": "", "policy": ""}
    base = _base(host, ports)
    if not base:
        return out
    http = client or httpx.Client(timeout=3.0, verify=False, trust_env=False,
                                  follow_redirects=False)
    try:
        if out["family"] in ("", "hikvision"):
            try:
                got = http.get(f"{base}/SDK/activateStatus").text[:4000]
            except (httpx.HTTPError, httpx.InvalidURL, OSError):
                got = ""
            if m := re.search(r"<Activated>\s*(true|false)", got, re.I):
                out.update(family="hikvision", maker=maker or "Hikvision",
                           state=READY if m.group(1).lower() == "true" else NEW)
                return out
        if out["family"] in ("", "axis"):
            found = axis_driver.state(host, http, base)
            if found.get("model") or found.get("policy") or found.get("setup"):
                out.update(family="axis", maker="Axis",
                           state=NEW if found.get("setup") else READY,
                           **{k: found.get(k) or "" for k in
                              ("model", "serial", "firmware", "policy")})
                return out
        if out["family"] == "dahua" or (not out["family"] and 37777 in ports):
            try:
                got = http.post(f"{base}/OutsideCmd", json={
                    "method": "DevInit.getStatus", "params": None, "id": 1}).json()
                state = dahua_driver.setup_state((got.get("params") or {}).get("Init"))
            except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, AttributeError):
                state = ""
            out.update(family="dahua", maker=maker or "Dahua", state=state)
    finally:
        if client is None:
            http.close()
    return out


def look(host: str, hint: str = "") -> dict:
    """Everything known about the device at ``host`` without a login, or
    ``{"ports": []}`` when nothing answers there."""
    ports = lanscan._open_ports(host, 2.0)
    mac = mac_of(host)
    maker = neighbors.camera_maker(mac) or hint
    if not ports:
        return {"host": host, "ports": [], "mac": mac, "maker": maker, "family": family(maker),
                "state": "", "model": "", "serial": "", "firmware": "", "policy": ""}
    if not maker:
        maker = {"reolink": "Reolink", "dahua": "", "hikvision": ""}.get(
            streampaths.likely_brand(ports) or "", "")
    found = ask(host, ports, maker)
    return {"host": host, "ports": ports, "mac": mac, **found}


def onvif_address(host: str, ports: list) -> str:
    return onvif.find_service(host, [p for p in lanscan.ONVIF_PORTS if p in ports], 3.0)
