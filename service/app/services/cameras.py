"""The camera store, persisted to data_dir/cameras.json.

A camera is a plain dict (see ``_ALLOWED_FIELDS`` and the design data model).
Credentials never leave the server: ``public_view`` replaces a non-empty
username/password with the ``"__set__"`` sentinel, and ``update`` treats an
incoming ``"__set__"`` as "keep the stored value". The store is backed by the
shared atomic StateFile so multiple workers agree and it survives a restart.
"""
from __future__ import annotations

import re
import secrets
import threading
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from ..config import settings
from ..statefile import StateFile

# The sentinel returned in place of a stored secret, and accepted back on an
# update to mean "leave the stored value alone".
SECRET_SENTINEL = "__set__"

# The only keys a camera dict may carry. Anything else in an incoming payload is
# dropped so a stray field can never be persisted.
_ALLOWED_FIELDS = {
    "id", "name", "enabled", "order", "source",
    "main_url", "sub_url", "snapshot_url",
    "username", "password", "ha_entity",
    "main_resolution", "sub_resolution",
    "main_codec", "sub_codec",
    "fullscreen_uses_main", "allow_self_signed",
    "model",
}
# Kept by the server and never taken from a request: the device's MAC, which is
# how a camera is recognised after its address changes, and a count of changes,
# which is how an open grid knows to dial a camera again.
_SERVER_FIELDS = {"mac": "", "rev": 0}
# What belongs to the camera's place on the display rather than to the device,
# and so stays when another camera takes that place.
_KEPT_ON_REPLACE = ("id", "name", "order", "enabled", "fullscreen_uses_main")
# Addresses the stream engine opens over the network. Its other source types
# (local programs, files, chained sources) are not cameras.
_STREAM_SCHEMES = frozenset({
    "rtsp", "rtsps", "rtspx", "rtmp", "http", "https", "tcp", "onvif", "isapi",
    "dvrip", "bubble", "tapo", "vigi", "kasa", "gopro",
})

# The address fields. A login typed into one of these (``user:pass@host`` or a
# ``password=`` style query value) is a stored secret like the password field:
# it is masked in every browser-facing view and restored on an edit.
_URL_FIELDS = ("main_url", "sub_url", "snapshot_url")
_URL_LABELS = {"main_url": "main stream address", "sub_url": "sub stream address",
               "snapshot_url": "snapshot address"}
_SECRET_QUERY_KEYS = frozenset({
    "password", "passwd", "pwd", "pass", "token", "secret", "key", "apikey",
    "api_key", "auth",
})
_URL_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*://)([^/?#]*)(.*)$", re.S)

# Sources that do not carry a direct RTSP main_url (their feed is resolved from
# a token or entity instead).
_URL_OPTIONAL_SOURCES = {"homeassistant"}

_lock = threading.Lock()
_store: Optional[StateFile] = None
_store_path: Optional[Path] = None


class CameraError(ValueError):
    """Raised on invalid camera input (missing name or main_url)."""


def _get_store() -> StateFile:
    """The StateFile for the current data_dir, rebuilt if data_dir changed.

    Resolved lazily (not at import) so tests that repoint data_dir get a fresh
    store rather than one bound to the import-time path.
    """
    global _store, _store_path
    path = Path(settings.data_dir) / "cameras.json"
    if _store is None or _store_path != path:
        _store = StateFile(path, default={"cameras": []})
        _store_path = path
    return _store


def _read_all() -> list[dict]:
    data = _get_store().read()
    cams = data.get("cameras") if isinstance(data, dict) else None
    return list(cams) if isinstance(cams, list) else []


def _write_all(cams: list[dict]) -> None:
    _get_store().write({"cameras": cams})


def _new_id(existing: list[dict]) -> str:
    taken = {c.get("id") for c in existing}
    while True:
        cid = "cam_" + secrets.token_hex(3)  # 6 hex chars
        if cid not in taken:
            return cid


def _clean(data: dict) -> dict:
    """Keep only allowed keys from an incoming payload."""
    return {k: v for k, v in data.items() if k in _ALLOWED_FIELDS}


def _normalize_new(data: dict) -> dict:
    """Build a full camera dict from a cleaned add payload, filling defaults."""
    cam = _clean(data)
    cam.setdefault("enabled", True)
    cam.setdefault("source", "manual")
    cam.setdefault("sub_url", None)
    cam.setdefault("snapshot_url", None)
    cam.setdefault("username", "")
    cam.setdefault("password", "")
    cam.setdefault("ha_entity", None)
    cam.setdefault("main_resolution", None)
    cam.setdefault("sub_resolution", None)
    cam.setdefault("main_codec", None)
    cam.setdefault("sub_codec", None)
    # None follows the display's own setting, including when that changes later.
    cam.setdefault("fullscreen_uses_main", None)
    cam.setdefault("model", "")
    cam.update(_SERVER_FIELDS)
    return cam


# Text fields and the longest value each may hold.
_TEXT_LIMITS = {
    "name": 120, "source": 32, "ha_entity": 255,
    "main_url": 2048, "sub_url": 2048, "snapshot_url": 2048,
    "username": 256, "password": 256,
    "main_codec": 16, "sub_codec": 16, "mac": 17, "model": 120,
}
# Where a camera came from. The settings page prints this as a badge, so it is
# held to the known values; anything else is stored as a hand-added camera.
_SOURCES = ("manual", "reolink", "onvif", "homeassistant")
_BOOL_FIELDS = ("enabled", "fullscreen_uses_main", "allow_self_signed")
_TRUE_WORDS = ("1", "true", "on", "yes")
_FALSE_WORDS = ("0", "false", "off", "no", "")


def _check_fields(cam: dict) -> None:
    """Hold every field to its type and size, coercing what a form sends.

    A stored camera is read by the grid, the budget and the sort on every
    request, so a value of the wrong type must be refused here, at the door,
    instead of breaking those readers later.
    """
    if cam.get("source") not in _SOURCES:
        cam["source"] = "manual"
    for field, limit in _TEXT_LIMITS.items():
        value = cam.get(field)
        if value is None:
            continue
        if not isinstance(value, str) or len(value) > limit:
            raise CameraError(f"The camera's {field.replace('_', ' ')} is not usable.")
    for field in _BOOL_FIELDS:
        # None is a real value here: "not set", which readers treat as the
        # default (shown on the grid, the display's full screen choice).
        if cam.get(field) is None or isinstance(cam[field], bool):
            continue
        word = str(cam[field]).strip().lower() if isinstance(cam[field], (str, int)) else None
        if word in _TRUE_WORDS:
            cam[field] = True
        elif word in _FALSE_WORDS:
            cam[field] = False
        else:
            raise CameraError(f"The camera's {field.replace('_', ' ')} must be on or off.")
    if "order" in cam:
        try:
            if isinstance(cam["order"], (bool, float)):
                raise ValueError
            cam["order"] = int(cam["order"])
        except (TypeError, ValueError):
            raise CameraError("The camera's order must be a whole number.") from None
    for field in ("main_resolution", "sub_resolution"):
        value = cam.get(field)
        if value is None:
            continue
        if not (isinstance(value, list) and len(value) == 2
                and all(isinstance(n, int) and not isinstance(n, bool)
                        and 0 < n <= 100_000 for n in value)):
            raise CameraError(f"The camera's {field.replace('_', ' ')} is not usable.")


def _validate(cam: dict) -> None:
    _check_fields(cam)
    if not str(cam.get("name", "")).strip():
        raise CameraError("A camera needs a name.")
    source = str(cam.get("source", "manual"))
    # A camera that only offers stills is a snapshot-only tile, so a snapshot
    # address stands in for the stream address.
    if (source not in _URL_OPTIONAL_SOURCES
            and not (cam.get("main_url") or "").strip()
            and not (cam.get("snapshot_url") or "").strip()):
        raise CameraError("A camera needs a main stream address or a snapshot address.")
    for field in _URL_FIELDS:
        if (cam.get(field) or "").strip():
            check_stream_url(cam[field], field)


def check_stream_url(url: str, field: str = "main_url") -> None:
    """Raise CameraError unless ``url`` is a network address for ``field``."""
    url = url.strip()
    allowed = ("http", "https") if field == "snapshot_url" else _STREAM_SCHEMES
    if not _URL_RE.match(url) or url.split("://", 1)[0].lower() not in allowed:
        example = "http://" if field == "snapshot_url" else "rtsp://"
        raise CameraError(f"The {_URL_LABELS[field]} must be a full address, "
                          f"for example one starting with {example}.")


def _split_url(url: str):
    """``(scheme, userinfo, hostport, path, query, fragment)`` or None.

    A plain string split that changes no byte of the address, so a masked URL
    differs from the stored one only where a secret was replaced.
    """
    m = _URL_RE.match(url or "")
    if not m:
        return None
    scheme, authority, rest = m.groups()
    userinfo, at, hostport = authority.rpartition("@")
    if not at:
        userinfo = ""
    rest, _hash, fragment = rest.partition("#")
    path, _q, query = rest.partition("?")
    return scheme, userinfo, hostport, path, query, (_hash + fragment)


def _join_url(scheme, userinfo, hostport, path, query, fragment) -> str:
    auth = f"{userinfo}@{hostport}" if userinfo else hostport
    return f"{scheme}{auth}{path}{'?' + query if query else ''}{fragment}"


def _map_query_secrets(query: str, fn) -> str:
    """Rewrite each secret query value through ``fn(key_lower, value)``."""
    if not query:
        return query
    parts = []
    for part in query.split("&"):
        key, eq, value = part.partition("=")
        if eq and value and key.lower() in _SECRET_QUERY_KEYS:
            value = fn(key.lower(), value)
        parts.append(f"{key}{eq}{value}")
    return "&".join(parts)


def mask_url(url, drop_userinfo: bool = False):
    """``url`` with any login it carries replaced by the sentinel.

    ``user:pass@host`` becomes ``user:__set__@host`` and a secret query value
    (``password=``, ``token=`` and the like) becomes ``__set__``. With
    ``drop_userinfo`` the whole ``user:pass@`` part is removed instead, for
    views that only need the address. Anything that is not a URL string is
    returned as it came.
    """
    if not isinstance(url, str):
        return url
    parts = _split_url(url)
    if parts is None:
        return url
    scheme, userinfo, hostport, path, query, fragment = parts
    if drop_userinfo:
        userinfo = ""
    elif userinfo:
        user, colon, pw = userinfo.partition(":")
        if colon and pw:
            userinfo = f"{user}:{SECRET_SENTINEL}"
    query = _map_query_secrets(query, lambda _k, _v: SECRET_SENTINEL)
    return _join_url(scheme, userinfo, hostport, path, query, fragment)


def unmask_url(url, stored):
    """Put the stored secrets back into a masked ``url`` from an edit.

    The reverse of ``mask_url``: wherever the incoming address still carries the
    sentinel, the matching secret from the ``stored`` address is used, so saving
    an edit form unchanged never loses a login. A secret the user retyped is
    kept as typed.
    """
    if not isinstance(url, str) or SECRET_SENTINEL not in url:
        return url
    parts = _split_url(url)
    old = _split_url(stored) if isinstance(stored, str) else None
    if parts is None or old is None:
        return url
    scheme, userinfo, hostport, path, query, fragment = parts
    old_pw = old[1].partition(":")[2]
    old_query = {}
    for part in old[4].split("&"):
        key, eq, value = part.partition("=")
        if eq:
            old_query.setdefault(key.lower(), value)
    user, colon, pw = userinfo.partition(":")
    if colon and pw == SECRET_SENTINEL and old_pw:
        userinfo = f"{user}:{old_pw}"
    query = _map_query_secrets(
        query, lambda k, v: old_query.get(k, v) if v == SECRET_SENTINEL else v)
    return _join_url(scheme, userinfo, hostport, path, query, fragment)


def public_view(camera: dict) -> dict:
    """A copy safe to send to the browser: secrets replaced with the sentinel.

    A non-empty username or password becomes ``"__set__"`` so the UI can show
    "a value is set" without ever receiving it; an empty one stays empty. A
    login typed into an address field is masked the same way (``mask_url``).
    """
    out = dict(camera)
    for field in ("username", "password"):
        if out.get(field):
            out[field] = SECRET_SENTINEL
    for field in _URL_FIELDS:
        if out.get(field):
            out[field] = mask_url(out[field])
    return out


def list_cameras() -> list[dict]:
    """All cameras, ordered by their ``order`` field (stored copies)."""
    cams = _read_all()
    return sorted(cams, key=lambda c: c.get("order", 0))


def get(camera_id: str) -> Optional[dict]:
    for c in _read_all():
        if c.get("id") == camera_id:
            return c
    return None


def add(data: dict) -> dict:
    """Create a camera from ``data``, assign an id and the next order, persist."""
    with _lock:
        cams = _read_all()
        cam = _normalize_new(data)
        _validate(cam)
        cam["id"] = _new_id(cams)
        orders = [c.get("order", 0) for c in cams]
        cam["order"] = (max(orders) + 1) if orders else 0
        cams.append(cam)
        _write_all(cams)
        return cam


def update(camera_id: str, data: dict) -> Optional[dict]:
    """Merge cleaned ``data`` into an existing camera and persist.

    A ``"__set__"`` sentinel for username/password keeps the stored secret.
    Returns the updated camera, or None if the id is unknown.
    """
    with _lock:
        cams = _read_all()
        for i, c in enumerate(cams):
            if c.get("id") != camera_id:
                continue
            patch = _clean(data)
            patch.pop("id", None)  # id is immutable
            for field in ("username", "password"):
                if patch.get(field) == SECRET_SENTINEL:
                    patch.pop(field)  # keep the stored secret
            for field in _URL_FIELDS:
                if field in patch:
                    patch[field] = unmask_url(patch[field], c.get(field))
            merged = {**c, **patch, "rev": c.get("rev", 0) + 1}
            _validate(merged)
            if stream_host(merged) != stream_host(c):
                merged["mac"] = ""  # another device, until it is learned again
            cams[i] = merged
            _write_all(cams)
            return merged
        return None


def stream_host(camera: dict) -> str:
    """The host a camera is reached at, or "" (a Home Assistant camera)."""
    for field in _URL_FIELDS:
        try:
            host = urlsplit(camera.get(field) or "").hostname
        except ValueError:
            continue
        if host:
            return host.lower()
    return ""


def _change(camera_id: str, fn, check: bool = True) -> Optional[dict]:
    """Store ``fn(camera)`` for one camera, or return None if the id is unknown."""
    with _lock:
        cams = _read_all()
        for i, c in enumerate(cams):
            if c.get("id") == camera_id:
                merged = fn(dict(c))
                if check:
                    _validate(merged)
                if merged != c:
                    cams[i] = merged
                    _write_all(cams)
                return merged
        return None


def replace(camera_id: str, data: dict) -> Optional[dict]:
    """Put another device in a saved camera's place.

    The place on the display stays (id, name, order, layouts); everything about
    the old device goes, its addresses and login included.
    """
    def swap(old: dict) -> dict:
        new = _normalize_new(data)
        name = str(new.get("name") or "").strip()
        new.update({k: old[k] for k in _KEPT_ON_REPLACE if k in old})
        if name:
            new["name"] = name
        new["rev"] = old.get("rev", 0) + 1
        return new
    return _change(camera_id, swap)


def with_host(url: str, old: str, new: str) -> str:
    """``url`` with ``new`` in place of the host ``old``; any other is kept."""
    parts = _split_url(url)
    if parts is None or not old:
        return url
    scheme, userinfo, hostport, path, query, fragment = parts
    name, colon, port = hostport.rpartition(":")
    if not colon or not port.isdigit():
        name, colon, port = hostport, "", ""
    if name.lower() != old:
        return url
    return _join_url(scheme, userinfo, f"{new}{colon}{port}", path, query, fragment)


def rehost(camera_id: str, host: str) -> Optional[dict]:
    """Point a camera's addresses at ``host``, keeping ports, paths and login."""
    def move(cam: dict) -> dict:
        old = stream_host(cam)
        for field in _URL_FIELDS:
            if cam.get(field):
                cam[field] = with_host(cam[field], old, host)
        cam["rev"] = cam.get("rev", 0) + 1
        return cam
    return _change(camera_id, move)


def learn_mac(camera_id: str, mac: str) -> Optional[dict]:
    """Remember which device a camera is, unless that is already known."""
    return _change(camera_id, check=False,
                   fn=lambda cam: cam if cam.get("mac") else {**cam, "mac": mac})


def probe_patch(camera: dict, main_probe: Optional[dict],
                sub_probe: Optional[dict]) -> dict:
    """The resolution/codec fields a go2rtc probe would backfill, without writing.

    Reads each stream's probe (``{"codec": str|None, "resolution": [w, h]|None}``
    from ``go2rtc.parse_probe``) and returns only the keys whose value is newly
    known and differs from what the camera already holds. An empty dict means
    nothing changed. Pure, so the merge rules are unit tested with fixture probe
    dicts and no go2rtc. A probe reading ``None`` (stream offline, unparseable)
    never clears a value the camera already learned.
    """
    patch: dict = {}
    for prefix, probe in (("main", main_probe), ("sub", sub_probe)):
        if not isinstance(probe, dict):
            continue
        res = probe.get("resolution")
        if (isinstance(res, list) and len(res) == 2
                and camera.get(f"{prefix}_resolution") != res):
            patch[f"{prefix}_resolution"] = res
        codec = probe.get("codec")
        if codec and camera.get(f"{prefix}_codec") != codec:
            patch[f"{prefix}_codec"] = codec
    return patch


def backfill(camera_id: str, main_probe: Optional[dict],
             sub_probe: Optional[dict]) -> Optional[dict]:
    """Store any newly-probed resolution/codec for a camera and persist.

    Writes only when ``probe_patch`` finds a change, so a repeated probe of an
    already-known camera does not churn the store. Returns the camera (updated
    or unchanged), or None if the id is unknown.
    """
    with _lock:
        cams = _read_all()
        for i, c in enumerate(cams):
            if c.get("id") != camera_id:
                continue
            patch = probe_patch(c, main_probe, sub_probe)
            if not patch:
                return c
            merged = {**c, **patch}
            cams[i] = merged
            _write_all(cams)
            return merged
        return None


def remove(camera_id: str) -> bool:
    with _lock:
        cams = _read_all()
        kept = [c for c in cams if c.get("id") != camera_id]
        if len(kept) == len(cams):
            return False
        _write_all(kept)
        return True


def reorder(ids: list[str]) -> list[dict]:
    """Reassign ``order`` to match the given id sequence.

    Ids present in the store but missing from ``ids`` keep a stable order after
    the listed ones, so a partial list never drops cameras.
    """
    with _lock:
        cams = _read_all()
        by_id = {c.get("id"): c for c in cams}
        order = 0
        for cid in ids:
            if cid in by_id:
                by_id[cid]["order"] = order
                order += 1
        for c in cams:
            if c.get("id") not in ids:
                c["order"] = order
                order += 1
        _write_all(cams)
        return sorted(cams, key=lambda c: c.get("order", 0))
