"""Measuring a stream and judging what was measured."""
import socket
import struct
import threading

import pytest

from app.services.diagnostics import checks, reach, stream
from app.services.diagnostics.sps import picture_size
from app.services.discovery import rtsp

# Written by x264 and x265 for these sizes.
SETS = [
    ("67640028acd940780227e5c044000003000400000300c83c60c658", "H264", [1920, 1080]),
    ("6764001eacd940a02ff97011000003000100000300320f162d96", "H264", [640, 360]),
    ("420101016000000300900000030000030078a003c08010e596566924caf0168080000003008000000c84",
     "H265", [1920, 1080]),
    ("420101016000000300900000030000030096a001402005a165959a4932bc05a02000000300200000030321",
     "H265", [2560, 1440]),
]
SPS = bytes.fromhex(SETS[1][0])


@pytest.mark.parametrize("data, codec, size", SETS)
def test_picture_size_from_real_encoders(data, codec, size):
    assert picture_size(bytes.fromhex(data), codec) == size


@pytest.mark.parametrize("data", (b"", b"\x67", b"\x67\x64\x00", b"\xff" * 40, b"\x67" + b"\0" * 60))
def test_a_broken_parameter_set_gives_no_size(data):
    assert picture_size(data, "H264") is None
    assert picture_size(data, "H265") is None


def packet(seq, stamp, payload):
    return struct.pack("!BBHII", 0x80, 96, seq & 0xFFFF, stamp & 0xFFFFFFFF, 1) + payload


def test_meter_counts_frames_gaps_and_full_pictures():
    meter = stream.Meter("H264")
    seq, start = 65530, 0xFFFFFFFF - 90000   # both wrap on the way
    for frame in range(100):
        key = frame % 50 == 0
        if key:
            meter.feed(packet(seq, start + frame * 3600, SPS), frame / 25)
            seq += 1
        meter.feed(packet(seq, start + frame * 3600,
                          b"\x7c" + (b"\x85" if key else b"\x81") + b"x" * 500), frame / 25)
        seq += 1 if frame != 30 else 4       # three packets went missing here
    got = meter.summary(4.0)
    assert got["lost"] == 3 and got["resolution"] == [640, 360]
    assert got["fps"] == 25 and got["keyframe_seconds"] == 2
    assert 95 < got["kbps"] < 110


def test_meter_ignores_what_is_not_rtp():
    meter = stream.Meter("H264")
    for junk in (b"", b"\x80", b"\x00" * 50, packet(1, 1, b"")):
        meter.feed(junk, 0.0)
    assert meter.packets == 1 and meter.summary(1.0)["resolution"] is None


def test_nal_kinds_in_every_packing():
    fu = b"\x7c\x85data"
    stap = b"\x18" + struct.pack("!H", len(SPS)) + SPS + struct.pack("!H", 3) + b"\x65ab"
    assert [k for k, _ in stream.nal_kinds(fu, "H264")] == ["key"]
    assert [k for k, _ in stream.nal_kinds(stap, "H264")] == ["sps", "key"]
    assert stream.nal_kinds(b"\x7c\x05data", "H264") == []      # the rest of one
    assert [k for k, _ in stream.nal_kinds(b"\x26\x01xyz", "H265")] == ["key"]
    assert [k for k, _ in stream.nal_kinds(b"\x62\x01\x93xyz", "H265")] == ["key"]


SDP = ("v=0\r\na=control:*\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\n"
       "a=fmtp:96 packetization-mode=1;sprop-parameter-sets=Z2QAHqzZQKAv+XARAAADAAEAAAMAMg8WLZY=,aOvjyyLA\r\n"
       "a=control:track1\r\nm=audio 0 RTP/AVP 0\r\na=control:track2\r\n")


def test_video_track_and_its_address():
    track = stream.video_track(SDP, "rtsp://cam:554/live")
    assert track["url"] == "rtsp://cam:554/live/track1" and track["codec"] == "H264"
    assert picture_size(track["sps"], "H264") == [640, 360]
    assert stream.has_audio(SDP) and stream.video_track("v=0\r\nm=audio 0 RTP/AVP 0\r\n", "x") is None


class Camera(threading.Thread):
    """A small RTSP camera that wants a login and sends video for a while."""

    def __init__(self, password="pw", frames=60, close=False):
        super().__init__(daemon=True)
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.password, self.frames, self.close, self.refused = password, frames, close, 0

    def run(self):
        conn, _ = self.sock.accept()
        with conn:
            data = b""
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                data += chunk
                while b"\r\n\r\n" in data:
                    head, data = data.split(b"\r\n\r\n", 1)
                    if not self.reply(conn, head.decode()):
                        return

    def reply(self, conn, head):
        method, uri = head.split()[:2]
        seq = next(x for x in head.splitlines() if x.startswith("CSeq"))
        auth = next((x for x in head.splitlines() if x.startswith("Authorization")), "")
        challenge = ['Digest realm="cam", nonce="n1"']
        want = rtsp.authorization(challenge, method, uri, "admin", self.password)
        if auth[15:] != want:
            self.refused += bool(auth)
            conn.sendall(f"RTSP/1.0 401 No\r\n{seq}\r\nWWW-Authenticate: {challenge[0]}\r\n\r\n".encode())
            return True
        if method == "DESCRIBE":
            # A camera that names an address of its own, as they do.
            conn.sendall(f"RTSP/1.0 200 OK\r\n{seq}\r\nContent-Base: rtsp://10.9.9.9/live/\r\n"
                         f"Content-Length: {len(SDP)}\r\n\r\n{SDP}".encode())
        elif method == "SETUP":
            conn.sendall(f"RTSP/1.0 200 OK\r\n{seq}\r\nSession: 77;timeout=60\r\n\r\n".encode())
        else:
            conn.sendall(f"RTSP/1.0 200 OK\r\n{seq}\r\n\r\n".encode())
            for n in range(self.frames):
                body = packet(n, n * 3600, b"\x65" + b"x" * 300 if n % 25 == 0 else b"\x41" + b"x" * 300)
                conn.sendall(b"$\x00" + struct.pack("!H", len(body)) + body)
            if self.close:
                return False
        return True


def test_play_measures_a_stream_behind_a_login():
    camera = Camera()
    camera.start()
    got = stream.play(f"rtsp://127.0.0.1:{camera.port}/live", "admin", "pw", seconds=0.5)
    assert got["status"] == rtsp.OK and got["packets"] == 60 and got["lost"] == 0
    assert got["fps"] == 25 and got["keyframe_seconds"] == 1 and got["resolution"] == [640, 360]
    assert got["audio"] and not got["open"] and camera.refused == 0


def test_play_tries_a_wrong_login_once_and_notices_a_cut():
    camera = Camera()
    camera.start()
    got = stream.play(f"rtsp://127.0.0.1:{camera.port}/live", "admin", "wrong", seconds=0.3)
    assert got["status"] == rtsp.LOGIN and camera.refused == 1
    camera = Camera(frames=10, close=True)
    camera.start()
    got = stream.play(f"rtsp://127.0.0.1:{camera.port}/live", "admin", "pw", seconds=2)
    assert got["cut"] and got["packets"] == 10


def sample(**more):
    return {"status": rtsp.OK, "codec": "H264", "resolution": [1920, 1080], "fps": 25.0,
            "kbps": 4096, "keyframe_seconds": 2.0, "lost": 0, "packets": 3000,
            "first_picture": 0.4, "audio": False, "open": False, **more}


@pytest.mark.parametrize("change, status, words", [
    ({}, "ok", "1920x1080, 25 fps, 4.1 Mb/s"), ({"lost": 30}, "warn", "never arrived"),
    ({"lost": 300}, "fail", "never arrived"), ({"cut": True}, "fail", "power supply"),
    ({"keyframe_seconds": 10.0}, "warn", "I-frame"), ({"fps": 3.0}, "warn", "jerky"),
    ({"first_picture": 6.0}, "warn", "first picture"), ({"packets": 0}, "fail", "no video"),
    ({"status": rtsp.MISSING}, "fail", "no stream"), ({"status": rtsp.LOGIN}, "fail", "login")])
def test_judging_a_stream(change, status, words):
    line = checks.judge_stream("Main stream", sample(**change))
    assert line["status"] == status and words in line["found"] + line["advice"]


def pings(lost=0, median=1.0, worst=3.0, sent=20):
    return {"sent": sent, "lost": lost, "median_ms": median, "worst_ms": worst}


@pytest.mark.parametrize("small, large, status, words", [
    (pings(), pings(), "ok", "20 of 20"), (pings(20), None, "fail", "No answer"),
    (pings(), pings(8), "fail", "bad cable"), (pings(1), pings(1), "warn", "lost"),
    (pings(6), pings(6), "fail", "lost"), (pings(0, 80.0, 90.0), pings(), "warn", "Wi-Fi")])
def test_judging_the_path(small, large, status, words):
    line = checks.judge_path(small, large)
    assert line["status"] == status and words in line["found"] + line["advice"]


def test_judging_clock_and_cable():
    assert checks.judge_clock(2)["status"] == "ok"
    assert checks.judge_clock(-30)["status"] == "info"
    assert checks.judge_clock(-86400 * 1460)["found"] == "1460 days behind."
    assert checks.judge_link({"cable": True, "speed": 100, "duplex": "full"})["status"] == "ok"
    assert "bent" in checks.judge_link({"cable": True, "speed": 10, "duplex": "half"})["advice"]
    assert checks.judge_link({"cable": False}) is None


def test_measuring_a_path_without_icmp():
    with socket.create_server(("127.0.0.1", 0)) as server:
        got = reach.connect_times("127.0.0.1", server.getsockname()[1], count=3)
    assert got["sent"] == 3 and got["lost"] == 0 and got["median_ms"] < 100
    assert reach.connect_times("127.0.0.1", 1, count=2)["lost"] == 2


def test_the_report_as_text_holds_what_to_do():
    text = checks.as_text({"maker": "Dahua", "model": "IPC", "address": "10.0.0.5",
                           "time": "2026-12-22T10:00:00Z", "serial": "S1", "firmware": "", "mac": "",
                           "lines": [checks.judge_clock(-7200), checks.judge_clock(0)]})
    assert "Dahua IPC at 10.0.0.5" in text and "[Check] Clock: 2 hours behind." in text
    assert "time server" in text and "[OK] Clock" in text and "Firmware" not in text
