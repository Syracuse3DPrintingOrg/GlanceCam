"""GlanceCam's side of the camera port: ask the root helper, and know which
stand-in address belongs to which camera.

The helper (scripts/pi/camera-port) sets one Ethernet port aside for a camera
plugged straight into this device. It is present only on a native install on a
Raspberry Pi or another Debian machine; everywhere else ``available`` is False
and the rest of the app carries on without it.
"""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import time

SOCKET_PATH = os.environ.get("GLANCECAM_PORT_SOCKET", "/run/glancecam-camera-port.sock")
# The stand-in addresses the helper hands to GlanceCam (never on a real network).
STAND_INS = ipaddress.ip_network("198.18.92.0/24")

_MAX_REPLY = 1024 * 1024
_FRESH = 2.0
_last: tuple = (0.0, {})


class PortError(Exception):
    """The helper refused; ``code`` says why, the text is for the reader."""

    def __init__(self, text: str, code: str = ""):
        super().__init__(text)
        self.code = code


def available() -> bool:
    return hasattr(socket, "AF_UNIX") and os.path.exists(SOCKET_PATH)


def ask(request: dict, timeout: float = 25.0) -> dict:
    """One request to the helper. Raises PortError."""
    global _last
    data = b""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(SOCKET_PATH)
            sock.sendall(json.dumps(request).encode() + b"\n")
            while not data.endswith(b"\n") and len(data) < _MAX_REPLY:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        reply = json.loads(data)
    except (OSError, ValueError, AttributeError) as exc:
        raise PortError("The camera port service did not answer. Run the installer "
                        f"again to repair it ({exc.__class__.__name__}).", "helper") from None
    if not isinstance(reply, dict) or not reply.get("ok"):
        raise PortError(str(reply.get("error") or "The camera port was not changed."),
                        str(reply.get("code") or ""))
    _last = (time.monotonic(), reply)
    return reply


def status() -> dict:
    """``{available, ports, session}``. Never raises."""
    if not available():
        return {"available": False, "ports": [], "session": None}
    try:
        reply = ask({"cmd": "status"})
    except PortError as exc:
        return {"available": True, "ports": [], "session": None, "error": str(exc)}
    return {"available": True, "ports": reply.get("ports") or [],
            "session": reply.get("session")}


def _devices() -> list:
    """What is on the port, asked at most every couple of seconds."""
    if not available():
        return []
    when, reply = _last
    if time.monotonic() - when > _FRESH:
        # An idle helper is not started just to hear that it has nothing.
        if not os.path.exists("/sys/class/net/gcam0"):
            return []
        try:
            reply = ask({"cmd": "status"}, timeout=5)
        except PortError:
            return []
    return ((reply.get("session") or {}).get("devices")) or []


def is_stand_in(host: str) -> bool:
    try:
        return ipaddress.ip_address(host) in STAND_INS
    except ValueError:
        return False


def device(host: str) -> dict:
    """The camera behind a stand-in address, or {}."""
    if not is_stand_in(host):
        return {}
    return next((d for d in _devices() if d.get("alias") == host), {})


def stand_in_for(mac: str) -> str:
    """The stand-in address of a camera that is on the port now, or ""."""
    return next((d["alias"] for d in _devices() if mac and d.get("mac") == mac), "")


def shown_address(host: str) -> str:
    """What to call ``host`` on a page: the camera's own address on the port."""
    return device(host).get("ip") or host


def serving_address(ports: list, address: str) -> str:
    """The port that has ``address``, or "". Pure.

    Used to refuse giving away the port a request came in on.
    """
    return next((p["name"] for p in ports if address in (p.get("addresses") or [])), "")
