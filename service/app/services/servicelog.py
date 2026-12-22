"""What was done to which camera, persisted to data_dir/service_log.json.

One entry per camera and job, with its MAC address, serial number, firmware and
address, so the record can be handed over after a visit. Passwords are never
part of it: ``add`` keeps named fields only.
"""
from __future__ import annotations

import csv
import io
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from ..config import settings
from ..statefile import StateFile

MAX_ENTRIES = 5000
FIELDS = ("time", "action", "result", "profile", "name", "maker", "model", "serial",
          "firmware", "mac", "address", "previous_address", "login", "viewer", "notes")
_HEADINGS = ("Time", "Action", "Result", "Profile", "Name", "Maker", "Model",
             "Serial number", "Firmware", "MAC address", "Address", "Previous address",
             "Administrator login", "Viewer account", "Notes")

_lock = threading.Lock()
_store: Optional[StateFile] = None
_store_path: Optional[Path] = None


def _get_store() -> StateFile:
    global _store, _store_path
    path = Path(settings.data_dir) / "service_log.json"
    if _store is None or _store_path != path:
        _store = StateFile(path, default={"entries": []})
        _store_path = path
    return _store


def _read() -> list:
    data = _get_store().read()
    rows = data.get("entries") if isinstance(data, dict) else None
    return list(rows) if isinstance(rows, list) else []


def add(action: str, result: str, steps: Optional[list] = None, **fields) -> dict:
    """Record one job. ``steps`` is ``[{label, status, detail}]``."""
    entry = {f: str(fields.get(f) or "")[:300] for f in FIELDS}
    entry.update(id="log_" + secrets.token_hex(4), action=action, result=result,
                 time=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 # Which saved login the camera has now: its name is in "login".
                 login_id=str(fields.get("login_id") or ""),
                 username=str(fields.get("username") or "")[:64])
    entry["steps"] = [{k: str(s.get(k) or "")[:300] for k in ("label", "status", "detail")}
                      for s in (steps or [])[:40]]
    with _lock:
        _get_store().write({"entries": (_read() + [entry])[-MAX_ENTRIES:]})
    return entry


def entries(text: str = "") -> list:
    """Newest first, those holding ``text`` in any field when it is given."""
    rows = _read()[::-1]
    words = text.lower().split()
    if words:
        rows = [r for r in rows
                if all(w in " ".join(str(r.get(f, "")) for f in FIELDS).lower() for w in words)]
    return rows


def get(entry_id: str) -> Optional[dict]:
    return next((r for r in _read() if r.get("id") == entry_id), None)


def last_for(mac: str) -> Optional[dict]:
    """The latest successful commissioning of the device with this MAC."""
    return next((r for r in _read()[::-1] if mac and r.get("mac") == mac
                 and r.get("action") == "Commissioned" and r.get("login_id")), None)


def commissioned() -> dict:
    """``{mac: entry}`` of every camera commissioned here, latest entry wins."""
    return {r["mac"]: r for r in _read()
            if r.get("mac") and r.get("action") == "Commissioned" and r.get("login_id")}


def remove(entry_id: str) -> bool:
    with _lock:
        rows = _read()
        kept = [r for r in rows if r.get("id") != entry_id]
        if len(kept) == len(rows):
            return False
        _get_store().write({"entries": kept})
        return True


def _cell(value: str) -> str:
    """Names and models come from cameras: one that starts like a formula must
    not be run by the spreadsheet that opens the file."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def to_csv(rows: list) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(_HEADINGS)
    for row in rows:
        writer.writerow([_cell(str(row.get(f, ""))) for f in FIELDS])
    return out.getvalue()
