"""The networks a camera search covers, persisted to data_dir/networks.json.

The networks this device is on are always listed, without being saved. What is
saved is what a person decided: a name, whether a network is searched, and
networks beyond the ones this device is on, such as a camera VLAN behind the
router. ``find`` looks for those: a network with a router at one of the usual
addresses answers from anywhere it can be reached.
"""
from __future__ import annotations

import errno
import ipaddress
import random
import secrets
import selectors
import socket
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from ..config import settings
from ..statefile import StateFile
from . import cameras
from .discovery import lanscan

MAX_NETWORKS = 64

_lock = threading.Lock()
_store: Optional[StateFile] = None
_store_path: Optional[Path] = None


class NetworkError(ValueError):
    """A network that cannot be saved; the message is for the reader."""


def _get_store() -> StateFile:
    global _store, _store_path
    path = Path(settings.data_dir) / "networks.json"
    if _store is None or _store_path != path:
        _store = StateFile(path, default={})
        _store_path = path
    return _store


def _read() -> list:
    data = _get_store().read()
    rows = data.get("networks") if isinstance(data, dict) else None
    if isinstance(rows, list):
        return [dict(r) for r in rows if isinstance(r, dict) and r.get("cidr")]
    # Before this list existed, ranges typed into a search were kept as a setting.
    try:
        nets = lanscan.parse_ranges(settings.camera_networks)
    except ValueError:
        nets = []
    return [{"id": f"net_{i}", "cidr": str(n), "name": "", "search": True}
            for i, n in enumerate(nets)]


def _write(rows: list) -> None:
    _get_store().write({"networks": rows})


def _one(text: str) -> str:
    nets = lanscan.parse_ranges(str(text or ""))
    if len(nets) != 1:
        raise NetworkError("Enter one network range, like 192.168.1.0/24.")
    return str(nets[0])


def _key(cidr: str) -> tuple:
    net = ipaddress.ip_network(cidr)
    return (int(net.network_address), net.prefixlen)


def merge(connected: list, saved: list, hosts: list) -> list:
    """The list as shown: every connected and every saved network once. Pure.

    ``connected`` is ``[(cidr, interface)]``; ``hosts`` are the addresses of
    saved cameras, counted per network.
    """
    rows = {}
    for cidr, interface in connected:
        rows[cidr] = {"id": "", "cidr": cidr, "name": "", "search": True,
                      "connected": True, "interface": interface}
    for item in saved:
        row = rows.setdefault(item["cidr"], {"cidr": item["cidr"], "connected": False,
                                             "interface": ""})
        row.update(id=item.get("id") or "", name=item.get("name") or "",
                   search=item.get("search") is not False)
    for row in rows.values():
        net = ipaddress.ip_network(row["cidr"])
        row["cameras"] = sum(1 for h in hosts if ipaddress.ip_address(h) in net)
        row["addresses"] = max(1, net.num_addresses - 2)
    return sorted(rows.values(), key=lambda r: (not r["connected"], _key(r["cidr"])))


def _camera_hosts() -> list:
    out = []
    for cam in cameras.list_cameras():
        try:
            out.append(str(ipaddress.IPv4Address(cameras.stream_host(cam))))
        except ValueError:
            pass
    return out


def listing(client_ip: str = "") -> list:
    """Every network, for the page. ``client_ip`` helps inside a container."""
    names = {net: name for name, _ip, net in lanscan.named_interfaces()}
    connected = [(net, names.get(net, "")) for net in lanscan.default_ranges(client_ip)
                 if not lanscan.looks_dockerish(net)]
    return merge(connected, _read(), _camera_hosts())


def chosen(client_ip: str = "") -> list:
    """The ranges a search covers unless it is told otherwise."""
    return [r["cidr"] for r in listing(client_ip) if r["search"]]


def add(cidr: str, name: str = "") -> dict:
    """Save a network, or rename and include one that is already listed."""
    cidr = _one(cidr)
    with _lock:
        rows = _read()
        row = next((r for r in rows if r["cidr"] == cidr), None)
        if row is None:
            if len(rows) >= MAX_NETWORKS:
                raise NetworkError(f"Up to {MAX_NETWORKS} networks can be kept.")
            row = {"id": "net_" + secrets.token_hex(3), "cidr": cidr, "name": ""}
            rows.append(row)
        row["name"] = str(name or row["name"]).strip()[:80]
        row["search"] = True
        _write(rows)
        return dict(row)


def change(cidr: str, name: Optional[str] = None, search: Optional[bool] = None) -> dict:
    """Name a network or take it in or out of the search, saving it if it was
    only listed because this device is on it."""
    cidr = _one(cidr)
    with _lock:
        rows = _read()
        row = next((r for r in rows if r["cidr"] == cidr), None)
        if row is None:
            row = {"id": "net_" + secrets.token_hex(3), "cidr": cidr, "name": "",
                   "search": True}
            rows.append(row)
        if name is not None:
            row["name"] = str(name).strip()[:80]
        if search is not None:
            row["search"] = bool(search)
        _write(rows)
        return dict(row)


def remove(cidr: str) -> bool:
    """Forget what was saved about a network. A connected one stays listed."""
    with _lock:
        rows = _read()
        kept = [r for r in rows if r["cidr"] != str(cidr)]
        if len(kept) == len(rows):
            return False
        _write(kept)
        return True


# --- finding networks this device can reach ----------------------------------

_ROUTER_PORTS = (443, 80, 53, 22)
_BATCH = 100       # addresses asked at once, four connections each
_WAIT = 1.2


def candidates(known: list) -> list:
    """Router addresses worth asking, one or two per likely network. Pure.

    All of 192.168, the first networks of 10 and 172.16 to 31, and the ones
    beside the networks this device already knows, which is where a site puts
    its camera network.
    """
    nets = [f"192.168.{n}" for n in range(256)]
    nets += [f"10.0.{n}" for n in range(256)] + [f"10.{n}.0" for n in range(1, 256)]
    nets += [f"10.{n}.{n}" for n in range(1, 256)] + [f"172.{n}.0" for n in range(16, 32)]
    for cidr in known:
        first, second, third, _last = cidr.split("/")[0].split(".")
        if first == "10" or first == "172":
            nets += [f"{first}.{second}.{n}" for n in range(256)]
        if first == "10":
            nets += [f"10.{n}.{third}" for n in range(256)]
    seen = [ipaddress.ip_network(c) for c in known]
    out = []
    for prefix in dict.fromkeys(nets):
        for last in (1, 254):
            ip = ipaddress.ip_address(f"{prefix}.{last}")
            if not any(ip in net for net in seen):
                out.append(str(ip))
    return out


def answering(hosts: list, timeout: float = _WAIT) -> set:
    """Which of ``hosts`` exist, judged by a TCP reply on a router's usual ports.

    A refusal counts: only a machine that is there can send one.
    """
    up: set = set()
    waiting: dict = {}
    with selectors.DefaultSelector() as sel:
        try:
            for host in hosts:
                for port in _ROUTER_PORTS:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    waiting[sock] = host
                    sock.setblocking(False)
                    code = sock.connect_ex((host, port))
                    if code in (0, errno.ECONNREFUSED):
                        up.add(host)
                    elif code in (errno.EINPROGRESS, errno.EWOULDBLOCK, 10035):
                        sel.register(sock, selectors.EVENT_WRITE)
            deadline = time.monotonic() + timeout
            while sel.get_map() and (left := deadline - time.monotonic()) > 0:
                for key, _events in sel.select(left):
                    sel.unregister(key.fileobj)
                    code = key.fileobj.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                    if code in (0, errno.ECONNREFUSED, 10061):
                        up.add(waiting[key.fileobj])
        except OSError:
            pass  # out of sockets: what was asked still counts
        finally:
            for sock in waiting:
                sock.close()
    return up


def find(known: list, report: Optional[Callable[[int, int], None]] = None,
         ask: Callable[[list], set] = answering) -> list:
    """Networks with a router this device can reach, beyond ``known``.

    A firewall that answers for every address would make each network look
    real, so an address nothing would use is asked in each one found: when that
    answers too, the reply says nothing about the network and it is left out.
    """
    hosts = candidates(known)
    up: set = set()
    for at in range(0, len(hosts), _BATCH):
        if report:
            report(at, len(hosts))
        up |= ask(hosts[at:at + _BATCH])
    prefixes = {h.rsplit(".", 1)[0] for h in up}
    decoys = {p: [f"{p}.{n}" for n in random.sample(range(201, 250), 3)] for p in prefixes}
    if decoys:
        fooled = ask([h for hosts in decoys.values() for h in hosts])
        prefixes = {p for p in prefixes if not set(decoys[p]) <= fooled}
    if report:
        report(len(hosts), len(hosts))
    return sorted((f"{p}.0/24" for p in prefixes), key=_key)
