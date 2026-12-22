"""LAN scan for IP cameras: TCP port probe plus snapshot-path fingerprinting.

Probe every host on a /24 (or smaller) for the ports a camera commonly answers
on, then, for hosts speaking HTTP(S), try a short list of well-known snapshot
paths and keep the first that returns an actual image. A host that only speaks
RTSP is still reported (with a note) so the user knows a camera is there even
though we cannot build a browser snapshot for it. A host that answers 401/403 is
reported as needing a login, so the user can set it up with a username and password.

Ported from PantryRaider's ``camera_scan.py``. Kept pure where it counts: the
per-host probe takes an injectable ``fetch`` so tests exercise the tagging and
image-magic logic without a network, and the CIDR/interface helpers are plain
functions. Results are proposed Camera dicts (see ``discovery.PROPOSAL_FIELDS``)
that the settings UI can one-click add.
"""
from __future__ import annotations

import ipaddress
import re
import selectors
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

import httpx

from . import onvif, streampaths

# Ports a network camera commonly answers on. 554/8554 are RTSP (not viewable in
# a browser); 80 to 8443 are HTTP(S) front-ends that may expose a JPEG snapshot;
# 2020 and 8899 are ONVIF services; the last two are makers' own protocols.
CAMERA_PORTS = (554, 8554, 80, 88, 443, 2020, 8000, 8080, 8443, 8899, 34567, 37777)
_HTTP_PORTS = (80, 88, 8000, 8080)
# Where an ONVIF device service may listen, most common first.
ONVIF_PORTS = (80, 8000, 2020, 8080, 8899, 88)
# Dahua's and Xiongmai's own protocols. Nothing else uses them, so one of these
# is enough to call a host a camera or recorder.
_MAKER_PORTS = (34567, 37777)
_HTTPS_PORTS = (443, 8443)
_RTSP_PORTS = (554, 8554)

# Snapshot paths across common camera brands, each tagged with the brand it
# implies. Tried in order; the first that returns an image wins. The brand label
# is surfaced so the user can recognise their camera. Kept short so a host is
# probed quickly.
SNAPSHOT_PATHS_BRANDS = (
    ("/snapshot.jpg",                          ""),
    ("/snap.jpg",                              ""),
    ("/image.jpg",                             ""),
    ("/jpg/image.jpg",                         ""),
    ("/cgi-bin/snapshot.cgi",                  ""),
    ("/axis-cgi/jpg/image.cgi",                "Axis"),
    ("/ISAPI/Streaming/channels/101/picture",  "Hikvision"),
    ("/cgi-bin/api.cgi?cmd=Snap&channel=0",    "Reolink"),
    ("/onvif-http/snapshot",                   "ONVIF"),
    ("/tmpfs/auto.jpg",                        "Dahua/Amcrest"),
)

# A camera's little web server is slower to answer than its port is to open.
HTTP_TIMEOUT = 1.5
# Long enough for a camera on weak Wi-Fi, and for one resend of a lost first
# packet, which the system waits a second to do.
CONNECT_TIMEOUT = 1.5

# A network this device is on is narrowed to the /24 around it when it is larger
# than a /22: a bigger sweep is slow and almost never what was meant.
MAX_HOSTS = 1024
# The most one search covers, over all of its ranges: 32 networks of the usual size.
MAX_SEARCH = 8192


def _image_size(data: bytes) -> Optional[list]:
    """Best-effort ``[w, h]`` of a JPEG/PNG snapshot, or None.

    Pillow is optional: if it is not installed the scan still works, it just
    cannot report a resolution for a snapshot host.
    """
    try:
        from io import BytesIO

        from PIL import Image  # optional dependency, degrade gracefully
        with Image.open(BytesIO(data)) as im:
            w, h = im.size
        return [int(w), int(h)] if w and h else None
    except Exception:  # noqa: BLE001 - missing PIL or an unreadable image
        return None


def looks_like_image_bytes(data: bytes) -> bool:
    """True when a byte string begins with JPEG or PNG magic.

    Exported so the discovery preview endpoint validates a fetched body the same
    way the scan does, without duplicating the magic-byte check.
    """
    if not data:
        return False
    return data[:2] == b"\xff\xd8" or data[:3] == b"\x89PN"  # JPEG / PNG magic


def _looks_like_image(resp: httpx.Response) -> bool:
    """True when an HTTP response body is a JPEG/PNG image."""
    ctype = resp.headers.get("content-type", "").lower()
    if ctype.startswith("image/"):
        return True
    return looks_like_image_bytes(resp.content[:3])


def _open_ports(ip: str, timeout: float) -> list:
    """The camera ports open on ``ip``, all asked at once.

    Most addresses in a range are empty, and each of those costs one timeout
    this way instead of one per port.
    """
    found = []
    waiting: dict[socket.socket, int] = {}
    with selectors.DefaultSelector() as sel:
        try:
            for port in CAMERA_PORTS:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                waiting[sock] = port
                sock.setblocking(False)
                sock.connect_ex((ip, port))
                sel.register(sock, selectors.EVENT_WRITE)
            deadline = time.monotonic() + timeout
            left = len(waiting)
            while left and (wait := deadline - time.monotonic()) > 0:
                for key, _events in sel.select(wait):
                    sel.unregister(key.fileobj)
                    left -= 1
                    if key.fileobj.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) == 0:
                        found.append(waiting[key.fileobj])
        except OSError:
            pass
        finally:
            for sock in waiting:
                sock.close()
    return [p for p in CAMERA_PORTS if p in found]


def _probe_http(ip: str, port: int, scheme: str, timeout: float,
                fetch: Optional[Callable] = None) -> tuple[str, bool, str, Optional[list]]:
    """Probe snapshot paths on ``scheme://ip:port``.

    Returns ``(snapshot_url, auth_required, brand, resolution)``. A 200 image
    wins immediately, with the brand implied by the matching path and the
    resolution where Pillow can read it; a 401/403 on any path records
    auth_required, since a password-protected camera is still a camera.
    ``fetch`` is injectable for tests. Always verify=True: a self-signed camera
    is re-probed explicitly by the user later, never trusted blindly here.
    """
    def _default_fetch(url: str):
        return onvif.probe_client().get(url, timeout=timeout)
    fetch = fetch or _default_fetch
    default_port = 80 if scheme == "http" else 443
    base = f"{scheme}://{ip}" if port == default_port else f"{scheme}://{ip}:{port}"
    auth = False
    for path, brand in SNAPSHOT_PATHS_BRANDS:
        url = base + path
        try:
            resp = fetch(url)
        except Exception:  # noqa: BLE001 - one dead path never stops the probe
            continue
        code = getattr(resp, "status_code", 0)
        content = getattr(resp, "content", b"") or b""
        if code == 200 and _looks_like_image(resp):
            return url, False, brand, _image_size(content)
        if code == 200 and b'"rspCode"' in content[:2000]:
            # Reolink's API refusing a call with no login: a certain match.
            return "", True, "Reolink", None
        if code in (401, 403):
            auth = True
    return "", auth, "", None


def _proposal(ip: str, open_ports: list, snapshot_url: str, rtsp: bool,
              auth: bool, brand: str, resolution: Optional[list],
              brand_hint: str = "", xaddr: str = "") -> dict:
    """Build a proposed Camera dict from a probe result.

    Scanned hosts are proposed as ``manual`` cameras: the scan cannot know the
    RTSP stream path for a generic host, so ``main_url`` is left blank for the
    user (or the ONVIF/Reolink probes) to fill. The brand hint and any caveat go
    in ``notes``. When no snapshot path fingerprinted a brand, ``brand_hint`` is
    a guess from the open-port signature so a Reolink-style device stops showing
    up as merely "Unknown".
    """
    notes = []
    if brand:
        notes.append(f"Looks like {brand}.")
    elif brand_hint:
        notes.append(f"Ports look like {brand_hint.title()}.")
    return {
        "source": "manual",
        "name": f"Camera at {ip}",
        "main_url": None,
        "sub_url": None,
        "snapshot_url": snapshot_url or None,
        "main_resolution": resolution,
        "notes": " ".join(notes),
        # Extra fields the UI uses to drive the add/re-probe flow; harmless in a
        # saved camera because the store drops keys it does not allow.
        "ip": ip,
        "ports": open_ports,
        "brand": brand,
        # A port-signature guess, shown as "Reolink?" when no path confirmed a
        # brand; kept separate from ``brand`` so a guess never reads as certain.
        "brand_hint": brand_hint,
        "rtsp": rtsp,
        "auth_required": auth,
        "xaddr": xaddr,
    }


def probe_camera(ip: str, timeout: float = CONNECT_TIMEOUT,
                 fetch: Optional[Callable] = None) -> Optional[dict]:
    """Probe one host. Returns a proposal dict when it looks like a camera, else
    None (no camera port open, or an open port that fingerprints as nothing).

    A host is proposed when a snapshot was found, it answers RTSP, or a snapshot
    path needed auth. Hosts that merely have a camera port open but return
    nothing image-like are dropped so the results stay meaningful.
    """
    open_ports = _open_ports(ip, timeout)
    if not open_ports:
        return None
    snapshot_url = ""
    auth = False
    brand = ""
    resolution: Optional[list] = None
    for p in open_ports:
        scheme = "http" if p in _HTTP_PORTS else ("https" if p in _HTTPS_PORTS else "")
        if not scheme:
            continue
        url, a, b, res = _probe_http(ip, p, scheme, HTTP_TIMEOUT, fetch=fetch)
        auth = auth or a
        brand = brand or b
        if url:
            snapshot_url, resolution = url, res
        if url or b:
            break
    rtsp = any(p in _RTSP_PORTS for p in open_ports)
    xaddr = "" if fetch else onvif.find_service(
        ip, [p for p in ONVIF_PORTS if p in open_ports])
    if not (snapshot_url or rtsp or auth or xaddr
            or any(p in _MAKER_PORTS for p in open_ports)):
        return None
    # A guess from the open-port signature, only when no snapshot path named a
    # brand, so the UI can show "Reolink?" instead of "Unknown".
    brand_hint = "" if brand else (streampaths.likely_brand(open_ports) or "")
    return _proposal(ip, open_ports, snapshot_url, rtsp, auth, brand, resolution,
                     brand_hint, xaddr)


def _outbound_ip() -> Optional[str]:
    """This host's outbound interface address, or None.

    Connecting a UDP socket toward a public address sends nothing but lets the OS
    pick the outbound interface, whose address we read back.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return None


def _local_ips() -> set:
    """Addresses that resolve to this host, so a scan can skip itself."""
    ips = {"127.0.0.1"}
    out = _outbound_ip()
    if out:
        ips.add(out)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return ips


def _candidate_ips() -> set:
    """All non-loopback IPv4 addresses this host can see."""
    return {ip for ip in _local_ips() if not ip.startswith("127.")}


def _rank_ip(ip: str) -> int:
    """Lower rank = more likely a real home/office LAN. Docker's default bridge
    lives in 172.16/12, so that range is ranked last."""
    if ip.startswith("192.168."):
        return 0
    if ip.startswith("10."):
        return 1
    if ip.startswith("172."):
        return 3
    return 2


def looks_dockerish(cidr: str) -> bool:
    """True when a CIDR is in Docker's default bridge range (172.16/12)."""
    try:
        net = ipaddress.ip_network(cidr, strict=False)
        return net.subnet_of(ipaddress.ip_network("172.16.0.0/12"))
    except (ValueError, TypeError):
        return False


def best_lan_cidr() -> Optional[str]:
    """Best guess at the host's real LAN /24, preferring 192.168/10 over a Docker
    172.x interface. Returns None when nothing is found."""
    cands = _candidate_ips()
    if not cands:
        return None
    ip = sorted(cands, key=lambda x: (_rank_ip(x), x))[0]
    try:
        return str(ipaddress.ip_network(f"{ip}/24", strict=False))
    except ValueError:
        return None


# gcam: the way to the camera port, which has its own list (cameraport.py).
_VIRTUAL_IFACES = ("lo", "docker", "br-", "veth", "virbr", "tailscale", "wg",
                   "tun", "tap", "cni", "flannel", "podman", "gcam")


def local_interfaces() -> list:
    """``[(address, network), ...]`` for this host's real IPv4 interfaces."""
    return [(ip, net) for _name, ip, net in named_interfaces()]


def named_interfaces() -> list:
    """``[(name, address, network), ...]`` for the same interfaces.

    Linux only; an empty list elsewhere, where ``best_lan_cidr`` is used. A
    network wider than a /22 is narrowed to the /24 around the host.
    """
    try:
        import fcntl
        import struct
    except ImportError:
        return []
    out = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        def ask(name: str, request: int) -> str:
            packed = struct.pack("256s", name[:15].encode())
            return socket.inet_ntoa(fcntl.ioctl(sock.fileno(), request, packed)[20:24])
        for _index, name in socket.if_nameindex():
            if name.startswith(_VIRTUAL_IFACES):
                continue
            try:
                ip, mask = ask(name, 0x8915), ask(name, 0x891B)  # SIOCGIFADDR, NETMASK
                net = ipaddress.ip_network(f"{ip}/{mask}", strict=False)
            except (OSError, ValueError):
                continue
            if net.num_addresses > MAX_HOSTS:
                net = ipaddress.ip_network(f"{ip}/24", strict=False)
            if net.num_addresses >= 4 and _searchable(net):
                out.append((name, ip, str(net)))
    return out


def default_ranges(client_ip: str = "") -> list:
    """The networks a search covers when none are given.

    Every network this host is on. In a container that is only Docker's own, so
    the network of the browser asking is offered instead when it is a home one.
    """
    nets = [net for _ip, net in local_interfaces() if not looks_dockerish(net)]
    if not nets:
        best = best_lan_cidr()
        nets = [best] if best else []
        if (not nets or looks_dockerish(nets[0])) and client_ip:
            try:
                near = ipaddress.ip_network(f"{client_ip}/24", strict=False)
            except ValueError:
                near = None
            if near and near.version == 4 and _searchable(near) \
                    and not looks_dockerish(str(near)):
                nets = [str(near)]
    return list(dict.fromkeys(nets))


def _searchable(net) -> bool:
    """Private and carrier-grade ranges only: cameras live there, and a search
    never reaches out to the internet or into this host."""
    shared = ipaddress.ip_network("100.64.0.0/10")
    return bool((net.is_private or net.subnet_of(shared))
                and not (net.is_loopback or net.is_link_local or net.is_multicast
                         or net.is_unspecified or net.is_reserved))


def parse_ranges(text: str) -> list:
    """The networks named in ``text`` (commas or spaces between them).

    Raises ValueError with a message for the reader.
    """
    nets = []
    for part in re.split(r"[\s,;]+", (text or "").strip()):
        if not part:
            continue
        try:
            net = ipaddress.IPv4Network(part, strict=False)
        except ValueError:
            raise ValueError(f"{part[:40]} is not a valid network range. "
                             "Enter one like 192.168.1.0/24.") from None
        if not _searchable(net):
            raise ValueError(f"{part[:40]} is not a private network range.")
        nets.append(net)
    nets = list(ipaddress.collapse_addresses(nets))
    if sum(n.num_addresses for n in nets) > MAX_SEARCH:
        raise ValueError(f"That is too large to search at once. A search covers up to "
                         f"{MAX_SEARCH} addresses, or 32 networks the size of a /24.")
    return nets


def _workers() -> int:
    """How many hosts to ask at once.

    Each takes one socket per port, and a service starts with room for 1024
    open files, so that is raised first where the system allows it.
    """
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft < 4096:
            want = 4096 if hard == resource.RLIM_INFINITY else min(4096, hard)
            resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
            soft = want
    except (ImportError, OSError, ValueError):
        return 64
    return 160 if soft >= 4096 else 64


def scan(cidr: str, timeout: float = CONNECT_TIMEOUT, concurrency: int = 0,
         fetch: Optional[Callable] = None,
         report: Optional[Callable[[int, int], None]] = None) -> dict:
    """Scan one or more network ranges for IP cameras.

    Returns ``{"cameras": [proposal, ...], "scanned": int}`` or
    ``{"error": ...}``. ``report(done, total)`` is called as hosts complete so a
    polling UI can show progress.
    """
    try:
        nets = parse_ranges(cidr)
    except ValueError as exc:
        return {"error": str(exc)}
    if not nets:
        return {"error": "Enter a network range like 192.168.1.0/24."}
    skip = _local_ips() | {ip for ip, _net in local_interfaces()}
    hosts = [str(h) for net in nets for h in net.hosts() if str(h) not in skip]
    total = len(hosts)
    if report:
        report(0, total)

    def _safe(ip: str) -> Optional[dict]:
        try:
            return probe_camera(ip, timeout, fetch=fetch)
        except Exception:  # noqa: BLE001 - one dead host never aborts the sweep
            return None

    cameras: list[dict] = []
    done = 0
    with ThreadPoolExecutor(max_workers=concurrency or _workers()) as pool:
        for result in pool.map(_safe, hosts):
            done += 1
            if report and (done % 16 == 0 or done == total):
                report(done, total)
            if result:
                cameras.append(result)
    cameras.sort(key=lambda c: tuple(int(o) for o in c["ip"].split(".")))
    return {"cameras": cameras, "scanned": total}
