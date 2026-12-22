"""How each maker's cameras leave the factory, and which logins to try.

``camera_defaults.json`` is a reference compiled from the makers' own manuals:
the published factory logins, what first use asks for, and the address a new
camera answers at. An installer's own additions (a distributor's standard
password, say) are kept in data_dir/factory_logins.json, and those are secrets.

Cameras lock an account after a few wrong passwords, so attempts are counted
per camera here: ``allow`` is asked before every one.
"""
from __future__ import annotations

import json
import secrets
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Optional

from ...config import settings
from ...statefile import StateFile
from ..credentials import SECRET_SENTINEL

# Hikvision, Dahua and Reolink lock an account at five to ten wrong logins.
# Three leaves room for the person's own attempt afterwards.
MAX_TRIES = 3
WINDOW = 30 * 60

_lock = threading.Lock()
_store: Optional[StateFile] = None
_store_path: Optional[Path] = None
_tries: dict = {}


class FactoryError(ValueError):
    """An addition that cannot be saved; the message is for the reader."""


@lru_cache(maxsize=1)
def catalogue() -> tuple:
    """Every maker in the reference, in name order."""
    try:
        data = json.loads(Path(__file__).with_name("camera_defaults.json").read_text())
        return tuple(sorted(data["makers"], key=lambda m: m["maker"].lower()))
    except (OSError, ValueError, KeyError, TypeError):
        return ()


def entry(maker: str) -> dict:
    """The reference entry for a maker as a camera or a MAC address names it."""
    low = " ".join((maker or "").lower().split())
    if not low:
        return {}
    best: dict = {}
    longest = 0
    for item in catalogue():
        for name in (item["maker"], *item.get("also", ())):
            word = name.lower()
            if len(word) > longest and (word == low or word in low.split()
                                        or (len(word) > 4 and word in low)):
                best, longest = item, len(word)
    return best


def _get_store() -> StateFile:
    global _store, _store_path
    path = Path(settings.data_dir) / "factory_logins.json"
    if _store is None or _store_path != path:
        _store = StateFile(path, default={"logins": []})
        _store_path = path
    return _store


def _read() -> list:
    data = _get_store().read()
    rows = data.get("logins") if isinstance(data, dict) else None
    return list(rows) if isinstance(rows, list) else []


def additions() -> list:
    """The installer's own entries, passwords masked."""
    return [{**r, "password": SECRET_SENTINEL if r.get("password") else ""}
            for r in sorted(_read(), key=lambda r: (r.get("maker") or "").lower())]


def add(maker: str, username: str, password: str) -> dict:
    username, password = str(username or ""), str(password or "")
    if not username.strip() or len(username) > 64 or len(password) > 128:
        raise FactoryError("Enter the username and password cameras are delivered with.")
    row = {"id": "fac_" + secrets.token_hex(3), "maker": str(maker or "").strip()[:60],
           "username": username, "password": password}
    with _lock:
        rows = _read()
        if len(rows) >= 100:
            raise FactoryError("Up to 100 logins can be added.")
        _get_store().write({"logins": rows + [row]})
    return {**row, "password": SECRET_SENTINEL if password else ""}


def remove(login_id: str) -> bool:
    with _lock:
        rows = _read()
        kept = [r for r in rows if r.get("id") != login_id]
        if len(kept) == len(rows):
            return False
        _get_store().write({"logins": kept})
        return True


def logins(maker: str, set_up: bool = False) -> list:
    """``[(username, password)]`` to try on a camera of this maker, likeliest
    first: the installer's own, then the maker's.

    An addition without a maker is for any camera. A maker's login that no
    document of theirs confirms is shown in the reference and not tried, and
    none is tried on a camera that says it was ``set_up`` already."""
    found = entry(maker)
    names = {n.lower() for n in (found.get("maker", ""), *found.get("also", ()), maker) if n}
    own = [r for r in _read() if r.get("maker") and r["maker"].lower() in names]
    own += [r for r in _read() if not r.get("maker")]
    pairs = [(r["username"], r["password"]) for r in own]
    if not set_up:
        pairs += [(p["username"], p["password"]) for p in found.get("logins", ())
                  if p.get("confirmed")]
    return list(dict.fromkeys(pairs))


# --- counting attempts -------------------------------------------------------

def _recent(key: str) -> list:
    now = time.monotonic()
    kept = [t for t in _tries.get(key, []) if now - t < WINDOW]
    if kept:
        _tries[key] = kept
    else:
        _tries.pop(key, None)
    return kept


def allow(key: str) -> bool:
    """Count one factory login attempt on the camera ``key`` (its MAC address,
    or its address), unless it has had its share for now."""
    with _lock:
        if len(_recent(key)) >= MAX_TRIES:
            return False
        _tries.setdefault(key, []).append(time.monotonic())
        return True


def wait_minutes(key: str) -> int:
    """Minutes until another attempt is allowed, 0 when one is."""
    with _lock:
        recent = _recent(key)
    if len(recent) < MAX_TRIES:
        return 0
    return max(1, round((WINDOW - (time.monotonic() - recent[0])) / 60))


def accepted(key: str) -> None:
    """A login worked: the camera's own counter starts over, and so does this."""
    with _lock:
        _tries.pop(key, None)
