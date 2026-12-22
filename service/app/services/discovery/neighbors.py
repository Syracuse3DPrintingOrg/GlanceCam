"""Who is on the local network, from the host's own neighbour table.

A MAC address is the one thing about a camera that does not change when the
router hands it a new address, so it is how a saved camera is recognised after
a move, and its first half names the maker. The table only holds devices this
host has just exchanged packets with on its own network segment, so it is read
after a scan, and it is empty inside a container on a bridge network. Every
caller treats a missing MAC as normal.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Optional

_ARP_FILE = Path("/proc/net/arp")
_MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
_IP_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


def clean_mac(value) -> str:
    """A MAC as ``aa:bb:cc:dd:ee:ff``, or "" when it is not a usable one."""
    if not isinstance(value, str):
        return ""
    mac = value.strip().lower().replace("-", ":")
    if not _MAC_RE.match(mac) or mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
        return ""
    return mac


def parse_proc_arp(text: str) -> dict:
    """``{ip: mac}`` from Linux's /proc/net/arp."""
    out = {}
    for line in text.splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 4 and _IP_RE.match(cols[0]):
            mac = clean_mac(cols[3])
            if mac:
                out[cols[0]] = mac
    return out


def parse_arp_command(text: str) -> dict:
    """``{ip: mac}`` from Windows' ``arp -a``."""
    out = {}
    for line in text.splitlines():
        cols = line.split()
        if len(cols) >= 2 and _IP_RE.match(cols[0]):
            mac = clean_mac(cols[1])
            if mac:
                out[cols[0]] = mac
    return out


def without_shared(table: dict) -> dict:
    """Drop a MAC that answers for several addresses (a router, a proxy).

    Such a MAC identifies the box in between, not the device behind it, so it
    must never be stored as a camera's own.
    """
    counts: dict[str, int] = {}
    for mac in table.values():
        counts[mac] = counts.get(mac, 0) + 1
    return {ip: mac for ip, mac in table.items() if counts[mac] == 1}


def table() -> dict:
    """``{ip: mac}`` for this host's neighbours, or {} when it cannot be read."""
    try:
        if sys.platform == "win32":
            done = subprocess.run(["arp", "-a"], capture_output=True, text=True,
                                  timeout=5, check=False)
            return without_shared(parse_arp_command(done.stdout))
        return without_shared(parse_proc_arp(_ARP_FILE.read_text()))
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return {}


@lru_cache(maxsize=1)
def _makers() -> dict:
    try:
        data = json.loads(Path(__file__).with_name("camera_makers.json").read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def camera_maker(mac: str) -> str:
    """The camera maker a MAC belongs to, or "" for anything else."""
    return _makers().get(clean_mac(mac).replace(":", "")[:6], "")


def mac_of(ip: Optional[str]) -> str:
    """The MAC for one address, when this host knows it."""
    return table().get(ip or "", "")
