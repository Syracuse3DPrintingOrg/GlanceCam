"""The RTSP check: reading replies, answering a login, telling failures apart."""
import socket
import threading

from app.services.discovery import rtsp

_SDP = ("v=0\r\nm=audio 0 RTP/AVP 97\r\na=rtpmap:97 MPEG4-GENERIC/16000\r\n"
        "m=video 0 RTP/AVP 96\r\na=rtpmap:96 H265/90000\r\n")


def test_video_codec_skips_audio():
    assert rtsp.video_codec(_SDP) == "H265"
    assert rtsp.video_codec("m=video 0 RTP/AVP 26\r\n") == "MJPEG"
    assert rtsp.video_codec("m=audio 0 RTP/AVP 0\r\n") is None


def test_digest_matches_the_rfc_2617_example():
    header = rtsp.authorization(
        ['Digest realm="testrealm@host.com", nonce="dcd98b7102dd2f0e8b11d0f600bfb0c093"'],
        "GET", "/dir/index.html", "Mufasa", "Circle Of Life")
    assert 'response="670fd8c2df070c60b045671b8b24ff02"' in header


def test_basic_and_unknown_schemes():
    assert rtsp.authorization(["Basic realm=x"], "DESCRIBE", "u", "a", "b") == "Basic YTpi"
    assert rtsp.authorization(["Negotiate"], "DESCRIBE", "u", "a", "b") == ""


def _camera(monkeypatch, replies):
    """A one-connection fake camera; returns the requests it saw."""
    server = socket.create_server(("127.0.0.1", 0))
    seen = []

    def serve():
        conn, _ = server.accept()
        with conn:
            for reply in replies:
                seen.append(conn.recv(4096).decode())
                conn.sendall(reply)
        server.close()

    threading.Thread(target=serve, daemon=True).start()
    return f"rtsp://127.0.0.1:{server.getsockname()[1]}/s1", seen


_401 = (b"RTSP/1.0 401 Unauthorized\r\nCSeq: 1\r\n"
        b'WWW-Authenticate: Digest realm="cam", nonce="n1"\r\n\r\n')


def test_describe_logs_in_and_reads_the_codec(monkeypatch):
    body = _SDP.encode()
    ok = b"RTSP/1.0 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)
    url, seen = _camera(monkeypatch, [_401, ok])
    assert rtsp.describe(url, "admin", "pw") == {"status": "ok", "codec": "H265"}
    assert "Authorization" not in seen[0] and 'username="admin"' in seen[1]


def test_describe_stops_after_one_refusal(monkeypatch):
    url, seen = _camera(monkeypatch, [_401, _401])
    assert rtsp.describe(url, "admin", "wrong")["status"] == "login"
    assert len(seen) == 2


def test_describe_tells_missing_from_silent(monkeypatch):
    url, _ = _camera(monkeypatch, [b"RTSP/1.0 404 Not Found\r\n\r\n"])
    assert rtsp.describe(url)["status"] == "missing"
    with socket.create_server(("127.0.0.1", 0)) as gone:
        port = gone.getsockname()[1]
    assert rtsp.describe(f"rtsp://127.0.0.1:{port}/x")["status"] == "silent"


def test_describe_refuses_a_header_in_the_path():
    assert rtsp.describe("rtsp://192.0.2.1/x y")["status"] == "missing"
