"""Commissioning profiles: what every camera on a job gets.

Persisted to data_dir/profiles.json. A profile names saved logins, it does not
hold passwords.
"""
from __future__ import annotations

import ipaddress
import re
import secrets
import threading
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from ...config import settings
from ...statefile import StateFile
from .. import credentials

_lock = threading.Lock()
_store: Optional[StateFile] = None
_store_path: Optional[Path] = None

ADDRESSING = ("keep", "dhcp", "static")
DEFAULTS = {
    "name": "", "login_id": "", "viewer_id": "", "ntp": "", "zone": "",
    "streams": True, "close_services": True, "self_signed": True, "live": True,
    "addressing": "keep", "first": "", "prefix": 24, "gateway": "", "dns": "",
}
_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,252}[A-Za-z0-9])?$")


class ProfileError(ValueError):
    """A profile that cannot be used; the message is for the reader."""


def _get_store() -> StateFile:
    global _store, _store_path
    path = Path(settings.data_dir) / "profiles.json"
    if _store is None or _store_path != path:
        _store = StateFile(path, default={"profiles": []})
        _store_path = path
    return _store


def _read() -> list:
    data = _get_store().read()
    rows = data.get("profiles") if isinstance(data, dict) else None
    return [{**DEFAULTS, **r} for r in rows] if isinstance(rows, list) else []


def listing() -> list:
    return sorted(_read(), key=lambda p: p["name"].lower())


def get(profile_id: str) -> Optional[dict]:
    return next((p for p in _read() if p.get("id") == profile_id), None)


def _address(value, words: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return str(ipaddress.IPv4Address(text))
    except ValueError:
        raise ProfileError(f"The {words} is not a valid address.") from None


def password_problem(password: str) -> str:
    """Why a password will not do for a camera, or "". Pure.

    The common ground of the makers' rules, so that one login fits a mixed site.
    """
    kinds = sum(bool(re.search(p, password)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    if len(password) < 8 or kinds < 2 or not re.search(r"\d", password):
        return ("Camera passwords need at least 8 characters, with letters and digits. "
                "15 or 16 suit every maker: new Axis cameras ask for 15, and Hikvision "
                "takes 16 at most.")
    if re.search(r"[\s'\";:&#%<>\\/|^`{}]", password):
        return "Use letters, digits and ! @ $ * - _ + = . , ? only: some cameras refuse others."
    if len(password) > 31:
        return "Cameras take up to 31 characters at most, and Hikvision 16."
    return ""


def check(data: dict) -> dict:
    """A clean profile from a request, or ProfileError."""
    out = {k: data.get(k, v) for k, v in DEFAULTS.items()}
    out["name"] = str(out["name"] or "").strip()[:80]
    if not out["name"]:
        raise ProfileError("A profile needs a name.")
    for key in ("streams", "close_services", "self_signed", "live"):
        out[key] = out[key] is True or str(out[key]).lower() in ("1", "true", "on", "yes")
    for key, words in (("login_id", "administrator login"), ("viewer_id", "viewer login")):
        out[key] = str(out[key] or "")
        if not out[key]:
            continue
        found = credentials.resolve(out[key])
        if found is None:
            raise ProfileError(f"The {words} is no longer saved.")
        problem = password_problem(found[1])
        if problem:
            raise ProfileError(f"The {words}: {problem}")
        if key == "viewer_id" and not re.fullmatch(r"[A-Za-z0-9]{2,14}", found[0]):
            raise ProfileError("The viewer login needs a username of 2 to 14 letters and digits.")
    if not out["login_id"]:
        raise ProfileError("Choose the administrator login the cameras get.")
    if out["viewer_id"]:
        if out["viewer_id"] == out["login_id"]:
            raise ProfileError("The viewer login has to be another one than the administrator's.")
        if credentials.resolve(out["viewer_id"])[0].lower() in ("admin", "root"):
            raise ProfileError("The viewer login cannot be called admin or root.")
    out["ntp"] = str(out["ntp"] or "").strip()
    if out["ntp"] and not _HOST_RE.match(out["ntp"]):
        raise ProfileError("The time server is not a valid name or address.")
    out["zone"] = str(out["zone"] or "").strip()
    if out["zone"]:
        try:
            ZoneInfo(out["zone"])
        except Exception:  # noqa: BLE001 - several kinds, one meaning
            raise ProfileError("That time zone is not known. Use one like "
                               "America/New_York.") from None
    if out["addressing"] not in ADDRESSING:
        out["addressing"] = "keep"
    try:
        out["prefix"] = int(out["prefix"])
    except (TypeError, ValueError):
        raise ProfileError("The network size must be a number, such as 24.") from None
    for key, words in (("first", "first address"), ("gateway", "gateway"), ("dns", "DNS server")):
        out[key] = _address(out[key], words)
    if out["addressing"] == "static":
        if not 8 <= out["prefix"] <= 30:
            raise ProfileError("The network size must be between 8 and 30, such as 24.")
        if not out["first"]:
            raise ProfileError("Enter the first address to give out.")
        net = ipaddress.ip_network(f"{out['first']}/{out['prefix']}", strict=False)
        if not net.is_private or net.is_loopback or net.is_link_local:
            raise ProfileError("The first address is not in a private network range.")
        if out["first"] in (str(net.network_address), str(net.broadcast_address)):
            raise ProfileError("The first address cannot be the network's own.")
        if out["gateway"] and ipaddress.ip_address(out["gateway"]) not in net:
            raise ProfileError("The gateway is outside that network.")
    return out


def save(data: dict, profile_id: str = "") -> dict:
    clean = check(data)
    with _lock:
        rows = _read()
        if profile_id:
            if not any(p["id"] == profile_id for p in rows):
                raise ProfileError("That profile is no longer saved.")
            clean["id"] = profile_id
            rows = [clean if p["id"] == profile_id else p for p in rows]
        else:
            if len(rows) >= 100:
                raise ProfileError("Up to 100 profiles can be kept.")
            clean["id"] = "prof_" + secrets.token_hex(3)
            rows.append(clean)
        _get_store().write({"profiles": rows})
    return clean


def remove(profile_id: str) -> bool:
    with _lock:
        rows = _read()
        kept = [p for p in rows if p["id"] != profile_id]
        if len(kept) == len(rows):
            return False
        _get_store().write({"profiles": kept})
        return True


def uses(login_id: str) -> str:
    """The name of a profile that uses this saved login, or ""."""
    return next((p["name"] for p in _read()
                 if login_id and login_id in (p["login_id"], p["viewer_id"])), "")


def addresses(profile: dict, count: int, taken: set) -> list:
    """The next ``count`` free addresses from the profile's first one. Pure.

    Skips the gateway and everything in ``taken``. Raises ProfileError when the
    network has no room.
    """
    net = ipaddress.ip_network(f"{profile['first']}/{profile['prefix']}", strict=False)
    at, out = ipaddress.ip_address(profile["first"]), []
    while len(out) < count:
        if at not in net or at == net.broadcast_address:
            raise ProfileError("There are not enough free addresses after the first one.")
        if str(at) not in taken and str(at) != profile["gateway"]:
            out.append(str(at))
        at += 1
    return out
