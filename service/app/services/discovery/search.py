"""One search for every camera on the network.

ONVIF replies, the port scan and the neighbour table each see cameras the
others miss: a camera with its web page off, one that keeps quiet over ONVIF,
one that offers no stream at all. This runs them together and merges what they
report by address, so the list has one row per device.
"""
from __future__ import annotations

import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

from . import lanscan, neighbors, onvif

# How sure a row is. "camera" answered like one; "possible" only wants a login
# or serves a relay; "nostream" is made by a camera maker and offers nothing.
CAMERA, POSSIBLE, NO_STREAM = "camera", "possible", "nostream"


def merge(scanned: list, announced: list, macs: dict, nets: list) -> list:
    """One row per address from the three sources. Pure."""
    rows: dict[str, dict] = {}
    for found in scanned:
        ports = found.get("ports") or []
        # A login prompt could be a printer, and 8554 alone is usually a relay
        # such as go2rtc or Frigate, so neither is enough on its own.
        sure = bool(found.get("snapshot_url") or found.get("xaddr")
                    or found.get("brand") or 554 in ports
                    or any(p in lanscan._MAKER_PORTS for p in ports))
        rows[found["ip"]] = {
            "ip": found["ip"], "name": "", "model": "",
            "brand": found.get("brand") or "",
            "brand_hint": found.get("brand_hint") or "",
            "ports": ports, "xaddr": found.get("xaddr") or "",
            "kind": CAMERA if sure else POSSIBLE,
        }
    for dev in announced:
        ip = dev.get("ip") or ""
        if not ip:
            continue
        row = rows.setdefault(ip, {"ip": ip, "brand": "", "brand_hint": "",
                                   "ports": [], "xaddr": ""})
        row.update(name=(dev.get("name") or "")[:80],
                   model=(dev.get("hardware") or "")[:80], kind=CAMERA)
        row["xaddr"] = dev.get("xaddr") or row["xaddr"]
    for ip, mac in macs.items():
        maker = neighbors.camera_maker(mac)
        if ip in rows:
            rows[ip]["mac"] = mac
            if maker:
                rows[ip]["brand"] = rows[ip]["brand"] or maker
                rows[ip]["kind"] = CAMERA
        elif maker and any(ipaddress.ip_address(ip) in net for net in nets):
            rows[ip] = {"ip": ip, "name": "", "model": "", "brand": maker,
                        "brand_hint": "", "ports": [], "xaddr": "",
                        "mac": mac, "kind": NO_STREAM}
    for row in rows.values():
        row.setdefault("mac", "")
    return sorted(rows.values(), key=lambda r: ipaddress.ip_address(r["ip"]))


def run(ranges: str, report: Optional[Callable[[int, int], None]] = None) -> dict:
    """Search ``ranges``. Raises ValueError when they cannot be read."""
    nets = lanscan.parse_ranges(ranges)
    with ThreadPoolExecutor(max_workers=1) as pool:
        announced = pool.submit(
            onvif.ws_discovery, 4.0, [ip for ip, _net in lanscan.local_interfaces()])
        scanned = lanscan.scan(ranges, report=report)
        if scanned.get("error"):
            raise ValueError(scanned["error"])
        devices = [d for d in announced.result()
                   if _private(d.get("ip") or "")]
    return {"cameras": merge(scanned["cameras"], devices, neighbors.table(), nets),
            "scanned": scanned["scanned"]}


def _private(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_private
    except ValueError:
        return False


def host_ip(host: str) -> str:
    """The IPv4 address of a saved camera's host, or "" when unknown."""
    if not host:
        return ""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    try:
        return socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
    except (OSError, IndexError):
        return ""


def match_saved(rows: list, saved: list) -> list:
    """Say which saved cameras each row is. Pure.

    ``saved`` is ``[{id, name, ip, mac}]``. A row gains ``cameras`` (saved, at
    this address), ``moved`` (saved, last seen at another address: the MAC
    matches) and ``replaced`` (saved at this address, but a different device
    answers there now).
    """
    out = []
    for row in rows:
        row = {**row, "cameras": [], "moved": [], "replaced": []}
        for cam in saved:
            entry = {"id": cam["id"], "name": cam["name"]}
            known = bool(row["mac"] and cam.get("mac"))
            if cam.get("ip") == row["ip"]:
                same = not known or cam["mac"] == row["mac"]
                row["cameras" if same else "replaced"].append(entry)
            elif known and cam["mac"] == row["mac"]:
                row["moved"].append(entry)
        out.append(row)
    return out
