"""Generic atomic, mtime-gated JSON state file.

Cross-surface state (the camera list, and later any shared kiosk state) lives
in small JSON files under data_dir so multiple uvicorn workers agree and the
state survives a restart. This helper is the shared mechanism:

- Writes go to a temp file in the same directory and are renamed over the
  target (``os.replace``), so a crash mid-write never truncates the live file.
- Reads stat the file's mtime and only re-parse when it changed, so a hot read
  path costs one stat call once the value is cached.
- A threading.Lock guards the cache so concurrent workers in one process do not
  race.
- If the directory is not writable (tests, a read-only mount) the helper
  quietly degrades to in-memory behavior instead of raising.

The pattern mirrors PantryRaider's per-feature state files, generalized so
every consumer shares one tested implementation.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any


def write_private(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` as an owner-only (0600) file.

    The state files hold camera logins, so the file is created with its final
    mode instead of being narrowed after the fact. A leftover file from an
    interrupted write is replaced, and its mode corrected.
    """
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        try:
            os.fchmod(fd, 0o600)
        except (AttributeError, OSError):
            pass  # no fchmod on Windows; the data folder's ACL governs there
        with os.fdopen(fd, "w") as fh:
            fd = -1
            fh.write(text)
    finally:
        if fd != -1:
            os.close(fd)


def tighten_data_files(data_dir: str | os.PathLike) -> None:
    """Narrow every JSON file already in ``data_dir`` to owner-only (0600).

    Run once at startup so files written before they were created private stop
    being readable by other accounts on the machine. Best effort: a file that
    cannot be changed is left as it is.
    """
    try:
        paths = list(Path(data_dir).glob("*.json*"))
    except OSError:
        return
    for path in paths:
        try:
            if path.is_file() and not path.is_symlink():
                path.chmod(0o600)
        except OSError:
            pass


class StateFile:
    """An atomic, mtime-cached JSON document at ``path``."""

    def __init__(self, path: str | os.PathLike, default: Any = None) -> None:
        self._path = Path(path)
        self._default = default if default is not None else {}
        self._lock = threading.Lock()
        self._cache: Any = None
        self._mtime: int | None = None
        # In-memory fallback used only when the directory is unwritable.
        self._mem: Any = None

    @property
    def path(self) -> Path:
        return self._path

    def read(self) -> Any:
        """Return the current document, re-parsing only when the file changed.

        Returns a deep-ish copy semantics note: callers get the cached object,
        so treat the result as read-only or copy before mutating."""
        with self._lock:
            try:
                mtime = self._path.stat().st_mtime_ns
            except OSError:
                # No file yet, or unwritable dir: serve the in-memory value if we
                # have one, else the default.
                if self._mem is not None:
                    return self._mem
                return json.loads(json.dumps(self._default))
            if mtime == self._mtime and self._cache is not None:
                return self._cache
            try:
                data = json.loads(self._path.read_text())
            except (OSError, ValueError):
                # A torn or corrupt read never breaks a caller; keep what we have.
                if self._cache is not None:
                    return self._cache
                return json.loads(json.dumps(self._default))
            self._cache = data
            self._mtime = mtime
            return data

    def write(self, obj: Any) -> None:
        """Persist ``obj`` atomically. Degrades to an in-memory copy silently if
        the directory cannot be written."""
        with self._lock:
            self._mem = obj
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self._path.with_name(self._path.name + ".tmp")
                write_private(tmp, json.dumps(obj, indent=2))
                os.replace(tmp, self._path)
                self._cache = obj
                self._mtime = self._path.stat().st_mtime_ns
            except OSError:
                # data_dir not writable: keep the value in memory for this process.
                self._cache = obj
                self._mtime = None
