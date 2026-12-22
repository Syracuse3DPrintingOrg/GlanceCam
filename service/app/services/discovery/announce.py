"""Ask Hikvision and Dahua cameras to announce themselves.

Both makers' setup tools (SADP and ConfigTool) shout a question to everyone on
the cable and cameras answer the same way, whatever address they have. That
finds what no address scan can: a new camera still at its factory address, on a
network where nothing can reach it, and several new cameras that all have the
same address. The answers also say whether a first password has been set.

A question carries no login. Only devices on the same segment hear it.
"""
from __future__ import annotations

import ipaddress
import json
import socket
import struct
import time
import uuid
from typing import Optional

from ..commission.dahua_driver import setup_state
from . import neighbors, onvif

_HIK = ("239.255.255.250", 37020)
_DAHUA = ("239.255.255.251", 37810)


def hik_question() -> bytes:
    return ('<?xml version="1.0" encoding="utf-8"?><Probe>'
            f"<Uuid>{str(uuid.uuid4()).upper()}</Uuid><Types>inquiry</Types></Probe>").encode()


def dahua_question() -> bytes:
    body = json.dumps({"method": "DHDiscover.search", "params": {"mac": "", "uni": 1}}).encode()
    return struct.pack("<I4sIIIIII", 0x20, b"DHIP", 0, 0, len(body), 0, len(body), 0) + body


def _device(**fields) -> Optional[dict]:
    """A row, or None when it names no usable address or MAC."""
    out = {k: str(v or "").strip()[:80] for k, v in fields.items()}
    out["mac"] = neighbors.clean_mac(out.get("mac"))
    try:
        ip = ipaddress.IPv4Address(out.get("ip", ""))
    except ValueError:
        return None
    if not out["mac"] or not ip.is_private or ip.is_loopback or ip.is_unspecified:
        return None
    return out


def parse_hik(data: bytes) -> Optional[dict]:
    """One camera from a SADP answer, or None. Pure."""
    try:
        root = onvif._ET.fromstring(data)
    except Exception:  # noqa: BLE001 - anyone can send to a multicast group
        return None
    if onvif._local(root.tag) not in ("ProbeMatch", "Hello"):
        return None

    def get(name: str) -> str:
        return onvif._first_text(root, name)
    return _device(ip=get("IPv4Address"), mac=get("MAC"), maker="Hikvision",
                   model=get("DeviceDescription"), serial=get("DeviceSN"),
                   firmware=get("SoftwareVersion"), gateway=get("IPv4Gateway"),
                   # Firmware from before activation existed does not say.
                   state={"true": "ready", "false": "new"}.get(get("Activated").lower(), ""),
                   dhcp={"true": "yes", "false": "no"}.get(get("DHCP").lower(), ""))


def parse_dahua(data: bytes) -> Optional[dict]:
    """One camera from a DHDiscover answer, or None. Pure."""
    at = data.find(b"{")
    if at < 0:
        return None
    try:
        reply = json.loads(data[at:].rstrip(b"\0\n\r ").decode("utf-8", "replace"))
        info = reply["params"]["deviceInfo"]
        ip4 = info.get("IPv4Address") or {}
        vendor = str(info.get("Vendor") or "")
        return _device(ip=ip4.get("IPAddress"), mac=reply.get("mac"),
                       maker="Dahua" if vendor.lower() in ("", "private", "general") else vendor,
                       model=info.get("DeviceType"), serial=info.get("SerialNo"),
                       firmware=info.get("Version"), gateway=ip4.get("DefaultGateway"),
                       state=setup_state(info.get("Init")),
                       dhcp="yes" if ip4.get("DhcpEnable") else "no")
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _open(group: str, port: int, interfaces: list) -> Optional[socket.socket]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, struct.pack("b", 2))
        try:
            sock.bind(("", port))  # some answers go to the group, not to the asker
        except OSError:
            sock.bind(("", 0))
        for ip in interfaces:
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                                socket.inet_aton(group) + socket.inet_aton(ip))
            except OSError:
                pass
        sock.setblocking(False)
        return sock
    except OSError:
        sock.close()
        return None


def listen(interfaces: list, timeout: float = 4.0) -> list:
    """Every camera that answers within ``timeout``, once per MAC. Never raises."""
    import select
    kinds = []
    for (group, port), question, parse in ((_HIK, hik_question, parse_hik),
                                           (_DAHUA, dahua_question, parse_dahua)):
        sock = _open(group, port, interfaces)
        if sock:
            kinds.append((sock, group, port, question(), parse))
    found: dict = {}
    begun, asked = time.monotonic(), 0
    try:
        while kinds and (now := time.monotonic()) < begun + timeout:
            if now >= begun + asked * timeout / 4 and asked < 2:
                asked += 1
                for sock, group, port, question, _parse in kinds:
                    for ip in interfaces:
                        try:
                            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF,
                                            socket.inet_aton(ip))
                            sock.sendto(question, (group, port))
                        except OSError:
                            pass
                    try:
                        sock.sendto(question, ("255.255.255.255", port))
                    except OSError:
                        pass
            ready, _, _ = select.select([k[0] for k in kinds], [], [], 0.2)
            for sock, _group, _port, _question, parse in kinds:
                if sock not in ready:
                    continue
                try:
                    data, _sender = sock.recvfrom(65535)
                except OSError:
                    continue
                device = parse(data)
                if device:
                    found.setdefault(device["mac"], device)
    finally:
        for kind in kinds:
            kind[0].close()
    return list(found.values())
