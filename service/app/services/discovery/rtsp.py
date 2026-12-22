"""Ask a camera for one stream's description over RTSP, and nothing more.

A ``DESCRIBE`` tells apart the four answers that matter when setting a camera
up (it streams here, it wants another login, there is no stream at this path,
nothing answers) in a fraction of a second, without the streaming engine and
without playing the stream. Telling "wrong login" from "wrong path" also keeps
a search over common paths from repeating a bad password until the camera locks
the account.
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
import socket
import time
from typing import Optional
from urllib.parse import unquote, urlsplit

OK, LOGIN, MISSING, SILENT = "ok", "login", "missing", "silent"

MESSAGES = {
    LOGIN: "The camera did not accept that username or password.",
    MISSING: "The camera answered, but has no stream at that address.",
    SILENT: "Nothing answered at that address.",
}

_MAX_REPLY = 256 * 1024
_CODECS = {"H264": "H264", "H265": "H265", "HEVC": "H265", "JPEG": "MJPEG",
           "AV1": "AV1", "VP8": "VP8", "VP9": "VP9"}


def parse_response(raw: bytes) -> tuple[int, dict, str]:
    """``(status, headers, body)``; header names are lowercased, values listed."""
    head, _sep, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    m = re.match(r"RTSP/\d\.\d (\d{3})", lines[0] if lines else "")
    headers: dict[str, list] = {}
    for line in lines[1:]:
        key, colon, value = line.partition(":")
        if colon:
            headers.setdefault(key.strip().lower(), []).append(value.strip())
    return (int(m.group(1)) if m else 0), headers, body.decode("utf-8", "replace")


def video_codec(sdp: str) -> Optional[str]:
    """The codec of the first video track in an SDP body, or None."""
    in_video = False
    for line in sdp.splitlines():
        if line.startswith("m="):
            if in_video:
                break
            in_video = line.startswith("m=video")
            if in_video and re.search(r"RTP/\S+ 26\b", line):
                return "MJPEG"  # static payload type: no rtpmap needed
        elif in_video and (m := re.match(r"a=rtpmap:\d+ ([A-Za-z0-9]+)/", line)):
            if m.group(1).upper() in _CODECS:
                return _CODECS[m.group(1).upper()]
    return None


def authorization(challenges: list, method: str, uri: str,
                  username: str, password: str) -> str:
    """The Authorization header answering a 401, or "" when it cannot be."""
    digest = next((c for c in challenges if c.lower().startswith("digest")), "")
    if digest:
        fields = {k.lower(): v.strip('"') for k, v in
                  re.findall(r'(\w+)=("[^"]*"|[^,\s]+)', digest)}
        algorithm = fields.get("algorithm", "MD5").upper()
        fn = {"MD5": hashlib.md5, "SHA-256": hashlib.sha256}.get(algorithm)
        realm, nonce = fields.get("realm", ""), fields.get("nonce", "")
        if fn is None or not nonce:
            return ""

        def h(text: str) -> str:
            return fn(text.encode()).hexdigest()
        ha1, ha2 = h(f"{username}:{realm}:{password}"), h(f"{method}:{uri}")
        parts = [("username", username), ("realm", realm), ("nonce", nonce), ("uri", uri)]
        tail = ""
        if "auth" in [q.strip() for q in fields.get("qop", "").split(",")]:
            cnonce, nc = secrets.token_hex(8), "00000001"
            response = h(f"{ha1}:{nonce}:{nc}:{cnonce}:auth:{ha2}")
            tail = f', qop=auth, nc={nc}, cnonce="{cnonce}"'
        else:
            response = h(f"{ha1}:{nonce}:{ha2}")
        parts.append(("response", response))
        if "algorithm" in fields:
            tail += f", algorithm={algorithm}"
        if "opaque" in fields:
            tail += f', opaque="{fields["opaque"]}"'
        quoted = ", ".join('{}="{}"'.format(k, v.replace('"', "")) for k, v in parts)
        return f"Digest {quoted}{tail}"
    if any(c.lower().startswith("basic") for c in challenges):
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        return f"Basic {token}"
    return ""


def _read(sock: socket.socket, deadline: float) -> bytes:
    data = b""
    while len(data) < _MAX_REPLY:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        sock.settimeout(left)
        chunk = sock.recv(65536)
        if not chunk:
            break
        data += chunk
        if b"\r\n\r\n" in data:
            _status, headers, _body = parse_response(data)
            try:
                want = int((headers.get("content-length") or ["0"])[0])
            except ValueError:
                want = 0
            if len(data) - data.index(b"\r\n\r\n") - 4 >= want:
                break
    return data


def describe(url: str, username: str = "", password: str = "",
             timeout: float = 4.0) -> dict:
    """``{"status": ok|login|missing|silent, "codec": str|None}`` for a stream.

    A login inside ``url`` is used when none is passed. The caller checks the
    host with the SSRF guard first. Never raises.
    """
    try:
        parts = urlsplit((url or "").strip())
        host, port = parts.hostname, parts.port or 554
    except ValueError:
        return {"status": SILENT, "codec": None}
    if parts.scheme.lower() != "rtsp" or not host:
        return {"status": SILENT, "codec": None}
    if not username and parts.username:
        username, password = unquote(parts.username), unquote(parts.password or "")
    bare = f"[{host}]" if ":" in host else host
    uri = f"rtsp://{bare}:{port}{parts.path or '/'}" + (f"?{parts.query}" if parts.query else "")
    if re.search(r"[\s\x00-\x1f]", uri):
        return {"status": MISSING, "codec": None}

    deadline = time.monotonic() + timeout
    auth = ""
    try:
        with socket.create_connection((host, port), timeout=min(timeout, 2.5)) as sock:
            for seq in (1, 2):
                lines = [f"DESCRIBE {uri} RTSP/1.0", f"CSeq: {seq}",
                         "Accept: application/sdp", "User-Agent: GlanceCam"]
                if auth:
                    lines.append(f"Authorization: {auth}")
                sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
                status, headers, body = parse_response(_read(sock, deadline))
                if status != 401 or auth or not username:
                    break
                auth = authorization(headers.get("www-authenticate", []),
                                     "DESCRIBE", uri, username, password)
                if not auth:
                    break
    except OSError:
        return {"status": SILENT, "codec": None}
    if status == 200:
        return {"status": OK, "codec": video_codec(body)}
    if status in (401, 403):
        return {"status": LOGIN, "codec": None}
    return {"status": MISSING if status else SILENT, "codec": None}
