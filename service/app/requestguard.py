"""Which requests may change something.

GlanceCam runs without accounts on many networks, so a request is judged by
where it came from. A web page anywhere on the internet can make a visitor's
browser send requests to an address on the visitor's own network; the browser
says so in the Origin header, and that header is what is checked here.

- A change (anything but a read) with an Origin must come from GlanceCam's own
  pages. A request with no Origin comes from a program (Home Assistant, a Stream
  Deck, curl) and is answered.
- The service tools, which log in to cameras and take over a network port, also
  want to be asked by a name that belongs to this network. A public name that
  was pointed at this device (DNS rebinding) passes the first check, because
  the page and the address then share it.
"""
from __future__ import annotations

import ipaddress
import os
from urllib.parse import urlsplit

_PORTS = {"http": "80", "https": "443", "ws": "80", "wss": "443"}
# Names nobody can register: single words, and the endings kept for home and
# company networks.
_LOCAL_ENDINGS = (".local", ".lan", ".home", ".internal", ".localdomain",
                  ".home.arpa", ".localhost")
WRONG_ORIGIN = "This request came from another website, so it was not carried out."
WRONG_NAME = ("Open GlanceCam by its address or its .local name to use this. To allow "
              "another name, set GLANCECAM_HOSTS to it.")


def _host_port(netloc: str, scheme: str) -> tuple:
    parts = urlsplit(f"//{netloc}")
    try:
        port = parts.port
    except ValueError:
        return "", ""
    return (parts.hostname or "").lower(), str(port or _PORTS.get(scheme, ""))


def same_origin(origin: str, host: str, fetch_site: str = "") -> bool:
    """Whether ``origin`` is the page served at ``host``. Pure.

    ``host`` is the request's own Host header, so this holds for every address
    the device is reached at. Behind a proxy that rewrites it the browser's own
    verdict (Sec-Fetch-Site, which a page cannot set) is taken instead.
    """
    if not origin or fetch_site == "same-origin":
        return True
    if origin == "null":
        return False
    parts = urlsplit(origin)
    # A proxy that ends TLS makes the schemes differ, so only a port that was
    # written out is compared.
    theirs = _host_port(parts.netloc, parts.scheme)
    ours = _host_port(host, parts.scheme)
    return bool(theirs[0]) and theirs == ours


def local_name(host: str) -> bool:
    """Whether ``host`` can only mean this device on its own network. Pure but
    for the environment."""
    name, _port = _host_port(host, "http")
    if not name:
        return False
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    extra = [h.strip().lower() for h in os.environ.get("GLANCECAM_HOSTS", "").split(",")]
    return ("." not in name.rstrip(".") or name.endswith(_LOCAL_ENDINGS)
            or name in extra)
