"""Play a stream for a few seconds and measure what arrives.

Plays over RTSP itself, on one TCP connection, without the streaming engine:
the engine hides exactly what is being looked for here (when the first picture
came, how far apart the full pictures are, what never arrived).
"""
from __future__ import annotations

import base64
import re
import socket
import struct
import time
from typing import Optional
from urllib.parse import unquote, urljoin, urlsplit

from ..discovery import rtsp
from .sps import picture_size

MAX_BYTES = 80 * 1024 * 1024  # a stream that never stops must not fill memory


def video_track(sdp: str, base: str) -> Optional[dict]:
    """``{url, codec, clock, sps}`` for the first video track. Pure."""
    track, session_control = None, ""
    for line in sdp.splitlines():
        line = line.strip()
        if line.startswith("m="):
            if track:
                break
            if line.startswith("m=video"):
                track = {"url": "", "codec": rtsp.video_codec(sdp), "clock": 90000, "sps": b""}
        elif line.startswith("a=control:"):
            if track:
                track["url"] = line[10:].strip()
            else:
                session_control = line[10:].strip()
        elif track and (m := re.match(r"a=rtpmap:\d+ \S+?/(\d+)", line)):
            track["clock"] = int(m.group(1)) or 90000
        elif track and line.startswith("a=fmtp:"):
            m = (re.search(r"sprop-parameter-sets=([^,;\s]+)", line)
                 or re.search(r"sprop-sps=([^,;\s]+)", line))
            if m:
                try:
                    track["sps"] = base64.b64decode(m.group(1) + "==")
                except ValueError:
                    pass
    if track is None:
        return None
    if session_control and session_control != "*":
        base = urljoin(base, session_control)
    if not track["url"] or track["url"] == "*":
        track["url"] = base
    elif "://" not in track["url"]:
        track["url"] = base.rstrip("/") + "/" + track["url"]
    return track


def has_audio(sdp: str) -> bool:
    return any(line.startswith("m=audio") for line in sdp.splitlines())


def nal_kinds(payload: bytes, codec: str) -> list:
    """``[(kind, nal)]`` begun in one RTP payload; kind is key, sps or other.

    ``nal`` is only complete for parameter sets that fit a packet, which they
    do. Pure.
    """
    out = []

    def add(nal: bytes, number: int) -> None:
        if codec == "H264":
            kind = {5: "key", 7: "sps"}.get(number, "other")
        else:
            kind = "key" if 16 <= number <= 21 else "sps" if number == 33 else "other"
        out.append((kind, nal))

    if len(payload) < 3:
        return out
    if codec == "H264":
        number = payload[0] & 0x1F
        if number == 24:  # several units in one packet
            at = 1
            while at + 3 <= len(payload):
                size = struct.unpack_from("!H", payload, at)[0]
                nal = payload[at + 2:at + 2 + size]
                if nal:
                    add(nal, nal[0] & 0x1F)
                at += 2 + size
        elif number in (28, 29):  # one unit in several packets
            if payload[1] & 0x80:
                add(b"", payload[1] & 0x1F)
        else:
            add(payload, number)
    else:
        number = payload[0] >> 1 & 0x3F
        if number == 48:
            at = 2
            while at + 4 <= len(payload):
                size = struct.unpack_from("!H", payload, at)[0]
                nal = payload[at + 2:at + 2 + size]
                if nal:
                    add(nal, nal[0] >> 1 & 0x3F)
                at += 2 + size
        elif number == 49:
            if payload[2] & 0x80:
                add(b"", payload[2] & 0x3F)
        else:
            add(payload, number)
    return out


class Meter:
    """Counts over the RTP packets of one video track. Pure, fed by ``play``."""

    def __init__(self, codec: Optional[str], clock: int = 90000):
        self.codec, self.clock = codec, clock
        self.packets = self.lost = self.bytes = self.frames = 0
        self.keys: list = []       # media time of each full picture, in seconds
        self.size: Optional[list] = None
        self.started: Optional[float] = None
        self._seq: Optional[int] = None
        self._stamp: Optional[int] = None
        self._media = 0.0

    def feed(self, packet: bytes, now: float) -> None:
        if len(packet) < 12 or packet[0] >> 6 != 2:
            return
        seq, stamp = struct.unpack_from("!HI", packet, 2)
        at = 12 + (packet[0] & 0x0F) * 4
        if packet[0] & 0x10 and len(packet) >= at + 4:
            at += 4 + struct.unpack_from("!H", packet, at + 2)[0] * 4
        payload = packet[at:]
        if self._seq is not None:
            gap = (seq - self._seq - 1) & 0xFFFF
            if gap < 0x8000:
                self.lost += gap
        self._seq = seq
        if self._stamp is None or stamp != self._stamp:
            if self._stamp is not None:
                step = (stamp - self._stamp) & 0xFFFFFFFF
                if step < 0x80000000:
                    self._media += step / self.clock
            self._stamp = stamp
            self.frames += 1
        self.packets += 1
        self.bytes += len(packet)
        if self.started is None:
            self.started = now
        if self.codec in ("H264", "H265"):
            for kind, nal in nal_kinds(payload, self.codec):
                if kind == "key" and (not self.keys or self.keys[-1] != self._media):
                    self.keys.append(self._media)
                elif kind == "sps" and nal and self.size is None:
                    self.size = picture_size(nal, self.codec)
        elif self.codec == "MJPEG" and self.size is None and len(payload) >= 8:
            if payload[6] and payload[7]:
                self.size = [payload[6] * 8, payload[7] * 8]

    def summary(self, seconds: float) -> dict:
        media = self._media if self._media > 0.5 else seconds
        gaps = [b - a for a, b in zip(self.keys, self.keys[1:])]
        return {
            "packets": self.packets, "lost": self.lost,
            "fps": round((self.frames - 1) / media, 1) if self.frames > 1 and media else 0.0,
            "kbps": round(self.bytes * 8 / 1000 / seconds) if seconds > 0 else 0,
            "keyframe_seconds": round(max(gaps), 1) if gaps else None,
            "resolution": self.size,
        }


class _Client:
    """One RTSP connection with its login and counter."""

    def __init__(self, sock: socket.socket, username: str, password: str):
        self.sock, self.username, self.password = sock, username, password
        self.seq, self.challenges, self.buffer = 0, [], b""
        self.asked = False  # the camera wanted a login

    def ask(self, method: str, uri: str, deadline: float, **headers) -> tuple:
        for _attempt in (1, 2):
            self.seq += 1
            lines = [f"{method} {uri} RTSP/1.0", f"CSeq: {self.seq}", "User-Agent: GlanceCam"]
            sent = ""
            if self.challenges:
                sent = rtsp.authorization(self.challenges, method, uri,
                                          self.username, self.password)
                if sent:
                    lines.append(f"Authorization: {sent}")
            lines += [f"{k.replace('_', '-')}: {v}" for k, v in headers.items()]
            self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
            status, got, body = self._reply(deadline)
            if status != 401:
                return status, got, body
            self.asked = True
            fresh = got.get("www-authenticate", [])
            stale = any("stale=true" in c.lower().replace('"', "") for c in fresh)
            if not self.username or (sent and not stale):
                return status, got, body  # refused once is refused
            self.challenges = fresh
        return status, got, body

    def _more(self, deadline: float) -> None:
        left = deadline - time.monotonic()
        if left <= 0:
            raise socket.timeout()
        self.sock.settimeout(left)
        chunk = self.sock.recv(65536)
        if not chunk:
            raise ConnectionError("closed")
        self.buffer += chunk

    def _need(self, count: int, deadline: float) -> None:
        while len(self.buffer) < count:
            self._more(deadline)

    def _reply(self, deadline: float) -> tuple:
        while True:
            self._need(4, deadline)
            if self.buffer[:1] == b"$":  # media that came before the reply
                self.packet(deadline)
                continue
            while b"\r\n\r\n" not in self.buffer:
                if len(self.buffer) > 65536:
                    raise ConnectionError("no end to the reply")
                self._more(deadline)
            end = self.buffer.index(b"\r\n\r\n") + 4
            status, headers, _ = rtsp.parse_response(self.buffer[:end])
            try:
                size = min(int((headers.get("content-length") or ["0"])[0]), 262144)
            except ValueError:
                size = 0
            self._need(end + size, deadline)
            body = self.buffer[end:end + size].decode("utf-8", "replace")
            self.buffer = self.buffer[end + size:]
            return status, headers, body

    def packet(self, deadline: float) -> tuple:
        """``(channel, data)`` of the next interleaved packet."""
        while True:
            self._need(4, deadline)
            if self.buffer[:1] == b"$":
                size = struct.unpack("!H", self.buffer[2:4])[0]
                self._need(4 + size, deadline)
                channel, data = self.buffer[1], self.buffer[4:4 + size]
                self.buffer = self.buffer[4 + size:]
                return channel, data
            at = self.buffer.find(b"$", 1)  # a reply in between, or lost sync
            self.buffer = self.buffer[at:] if at > 0 else b""


def play(url: str, username: str = "", password: str = "", seconds: float = 6.0) -> dict:
    """Measure ``url``. Returns ``{status, codec, resolution, fps, kbps,
    keyframe_seconds, lost, packets, first_picture, audio, open}``; ``status`` is
    one of rtsp.py's, and ``open`` is True when no login was asked for.

    The caller checks the host with the SSRF guard first. Never raises.
    """
    out = {"status": rtsp.SILENT, "codec": None, "resolution": None, "fps": 0.0,
           "kbps": 0, "keyframe_seconds": None, "lost": 0, "packets": 0,
           "first_picture": None, "audio": False, "open": False}
    try:
        parts = urlsplit((url or "").strip())
        host, port = parts.hostname, parts.port or 554
    except ValueError:
        return out
    if parts.scheme.lower() != "rtsp" or not host or re.search(r"[\s\x00-\x1f]", url.strip()):
        return out
    if not username and parts.username:
        username, password = unquote(parts.username), unquote(parts.password or "")
    bare = f"[{host}]" if ":" in host else host
    uri = f"rtsp://{bare}:{port}{parts.path or '/'}" + (f"?{parts.query}" if parts.query else "")
    begun = time.monotonic()
    meter = None
    try:
        with socket.create_connection((host, port), timeout=3) as sock:
            client = _Client(sock, username, password)
            soon = begun + 6
            status, headers, sdp = client.ask("DESCRIBE", uri, soon, Accept="application/sdp")
            if status != 200:
                out["status"] = rtsp.LOGIN if status in (401, 403) else (
                    rtsp.MISSING if status else rtsp.SILENT)
                return out
            out["open"] = not client.asked
            base = (headers.get("content-base") or headers.get("content-location") or [uri])[0]
            # The camera's own idea of its address may be another one.
            at = urlsplit(base)
            base = f"rtsp://{bare}:{port}{at.path}" + (f"?{at.query}" if at.query else "")
            track = video_track(sdp, base)
            out["audio"] = has_audio(sdp)
            if track is None:
                out["status"] = rtsp.MISSING
                return out
            target = urlsplit(track["url"])
            track_uri = f"rtsp://{bare}:{port}{target.path}" + (
                f"?{target.query}" if target.query else "")
            out["codec"] = track["codec"]
            status, headers, _ = client.ask("SETUP", track_uri, soon,
                                            Transport="RTP/AVP/TCP;unicast;interleaved=0-1")
            if status != 200:
                out["status"] = rtsp.LOGIN if status in (401, 403) else rtsp.MISSING
                return out
            session = (headers.get("session") or [""])[0].split(";")[0].strip()
            status, _, _ = client.ask("PLAY", base, soon, Session=session, Range="npt=0.000-")
            if status != 200:
                out["status"] = rtsp.MISSING
                return out
            out["status"] = rtsp.OK
            meter = Meter(track["codec"], track["clock"])
            if track["sps"] and track["codec"] in ("H264", "H265"):
                meter.size = picture_size(track["sps"], track["codec"])
            asked = time.monotonic()
            until, first_by = asked + seconds + 8, asked + 8
            total = 0
            while time.monotonic() < until and total < MAX_BYTES:
                channel, data = client.packet(until if meter.started else first_by)
                total += len(data)
                if channel != 0:
                    continue
                now = time.monotonic()
                meter.feed(data, now)
                if meter.started is not None:
                    until = min(until, meter.started + seconds)
                if out["first_picture"] is None and (
                        meter.keys or (track["codec"] == "MJPEG" and meter.frames > 1)):
                    out["first_picture"] = round(now - asked, 1)
    except socket.timeout:
        pass  # went quiet: what arrived until then is the result
    except OSError:
        out["cut"] = meter is not None  # the camera ended the stream by itself
    if meter is not None:
        ran = time.monotonic() - (meter.started or time.monotonic())
        out.update(meter.summary(ran))
    return out
