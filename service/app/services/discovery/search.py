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

from . import announce, lanscan, neighbors, onvif

# How sure a row is. "camera" answered like one; "possible" only wants a login
# or serves a relay; "nostream" is made by a camera maker and offers nothing;
# "outside" announced itself from an address this network cannot reach.
CAMERA, POSSIBLE, NO_STREAM, OUTSIDE = "camera", "possible", "nostream", "outside"


def merge(scanned: list, announced: list, macs: dict, nets: list,
          vendor: list = (), local: list = ()) -> list:
    """One row per device from every source. Pure.

    ``vendor`` are the makers' own announcements (announce.py) and ``local`` the
    networks this host is on: a camera that announces an address in none of them
    cannot be reached, and gets a row of its own.
    """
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
    sharing: dict[str, set] = {}
    for dev in vendor:
        sharing.setdefault(dev["ip"], set()).add(dev["mac"])
    outside = []
    for dev in vendor:
        ip = dev["ip"]
        extra = {k: dev.get(k) or "" for k in ("model", "serial", "firmware", "state")}
        if ip in rows or any(ipaddress.ip_address(ip) in net for net in (*local, *nets)):
            row = rows.setdefault(ip, {"ip": ip, "name": "", "brand": "", "brand_hint": "",
                                       "ports": [], "xaddr": "", "model": ""})
            row.update({k: v for k, v in extra.items() if v}, kind=CAMERA)
            row["brand"] = row["brand"] or dev["maker"]
            row["mac"] = row.get("mac") or dev["mac"]
            row["sharing"] = len(sharing[ip])
        else:
            outside.append({"ip": ip, "name": "", "brand": dev["maker"], "brand_hint": "",
                            "ports": [], "xaddr": "", "mac": dev["mac"], "kind": OUTSIDE,
                            "sharing": len(sharing[ip]), **extra})
    out = []
    for row in [*rows.values(), *outside]:
        out.append({"mac": "", "state": "", "serial": "", "firmware": "", "sharing": 1, **row})
    return sorted(out, key=lambda r: (r["kind"] == OUTSIDE, ipaddress.ip_address(r["ip"]),
                                      r["mac"]))


def run(ranges: str, report: Optional[Callable[[int, int], None]] = None) -> dict:
    """Search ``ranges``. Raises ValueError when they cannot be read."""
    nets = lanscan.parse_ranges(ranges)
    interfaces = lanscan.local_interfaces()
    here = [ip for ip, _net in interfaces]
    with ThreadPoolExecutor(max_workers=2) as pool:
        announced = pool.submit(onvif.ws_discovery, 4.0, here)
        vendor = pool.submit(announce.listen, here)
        scanned = lanscan.scan(ranges, report=report)
        if scanned.get("error"):
            raise ValueError(scanned["error"])
        devices = [d for d in announced.result()
                   if _private(d.get("ip") or "")]
    local = [ipaddress.ip_network(net) for _ip, net in interfaces]
    return {"cameras": merge(scanned["cameras"], devices, neighbors.table(), nets,
                             vendor.result(), local),
            "scanned": scanned["scanned"], "networks": [str(n) for n in nets]}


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


def match_commissioned(rows: list, log: dict) -> list:
    """Mark devices this GlanceCam commissioned, by MAC. Pure.

    ``log`` is ``{mac: service log entry}``. Their login is known, so they can be
    added without typing it.
    """
    out = []
    for row in rows:
        done = log.get(row["mac"]) if row["mac"] else None
        out.append({**row, "commissioned": {"id": done["id"], "name": done.get("name") or ""}
                    if done else None})
    return out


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
            if row.get("kind") == OUTSIDE:
                # Its address means nothing here; only the device itself counts.
                if known and cam["mac"] == row["mac"]:
                    row["cameras"].append(entry)
            elif cam.get("ip") == row["ip"]:
                same = not known or cam["mac"] == row["mac"]
                row["cameras" if same else "replaced"].append(entry)
            elif known and cam["mac"] == row["mac"]:
                row["moved"].append(entry)
        out.append(row)
    return out
