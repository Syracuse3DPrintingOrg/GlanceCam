"""The login of a camera this GlanceCam commissioned.

A camera set up on the camera port turns up later on the network it was
installed on. Its MAC address says which one it is, so its login does not have
to be typed, or remembered, a second time.
"""
from __future__ import annotations

from typing import Optional

from .. import credentials, servicelog
from ..discovery import neighbors
from ..discovery.identify import clean_host


def login_for(log_id, address) -> Optional[tuple]:
    """``(username, password)`` for the camera at ``address``, or None.

    Only when the device there has the MAC address the entry was made for, so
    the login never goes to a stranger that took over the address.
    """
    if not log_id:
        return None
    entry = servicelog.get(str(log_id))
    if not entry or not entry.get("login_id") or not entry.get("mac"):
        return None
    from ..discovery.search import host_ip
    if neighbors.mac_of(host_ip(clean_host(str(address or "")))) != entry["mac"]:
        return None
    found = credentials.resolve(entry["login_id"])
    if found is None:
        return None
    return entry.get("username") or found[0], found[1]
