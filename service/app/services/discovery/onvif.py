"""Minimal, hand-rolled ONVIF discovery: no external onvif library.

Two jobs:

1. WS-Discovery: send a multicast Probe for ``NetworkVideoTransmitter`` to
   239.255.255.250:3702 and collect the ``ProbeMatch`` replies, each carrying
   the device's service address (XAddrs) and scopes (name, hardware, location).
2. Media queries: find the device's media service, read its profiles, group
   them by video source (a recorder carries one source per camera), and resolve
   the highest-resolution profile of each source as the main stream and the
   lowest as the sub stream.

ONVIF uses WS-Security ``UsernameToken`` with a ``PasswordDigest``: the digest is
``base64(sha1(nonce + created + password))``. ``created`` has to be close to the
camera's own clock, which on a camera with no internet is often years out, so
the clock is read first and the difference applied. Some cameras want HTTP
digest instead, so a 401 is answered once with that. Every SOAP body and reply
is built and parsed by pure functions so they unit-test against fixture XML
with no network.

A device's replies name further addresses (its media service, its streams).
Only the path and port of those are used: the host is always the one that was
asked, so a device can never point the server at another machine.

XML is parsed with defusedxml when present (it hardens against entity-expansion
and external-entity attacks on data that ultimately comes off the LAN), falling
back to the stdlib parser. Element lookups match on local tag name so the many
ONVIF namespaces do not have to be tracked.
"""
from __future__ import annotations

import base64
import hashlib
import socket
import struct
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Optional
from urllib.parse import urlsplit, urlunsplit

import httpx

try:  # defusedxml hardens XML parsing; the stdlib parser is the fallback.
    from defusedxml import ElementTree as _ET
except Exception:  # noqa: BLE001 - defusedxml is optional
    import xml.etree.ElementTree as _ET  # type: ignore

_WSD_ADDR = "239.255.255.250"
_WSD_PORT = 3702

# More video sources than a home recorder has; a cap on work, not a feature.
MAX_CHANNELS = 32

_NS_SOAP = "http://www.w3.org/2003/05/soap-envelope"
_NS_WSA = "http://schemas.xmlsoap.org/ws/2004/08/addressing"
_NS_WSD = "http://schemas.xmlsoap.org/ws/2005/04/discovery"
_NS_DN = "http://www.onvif.org/ver10/network/wsdl"
_NS_TDS = "http://www.onvif.org/ver10/device/wsdl"
_NS_TRT = "http://www.onvif.org/ver10/media/wsdl"
_NS_TT = "http://www.onvif.org/ver10/schema"
_NS_WSSE = ("http://docs.oasis-open.org/wss/2004/01/"
            "oasis-200401-wss-wssecurity-secext-1.0.xsd")
_NS_WSU = ("http://docs.oasis-open.org/wss/2004/01/"
           "oasis-200401-wss-wssecurity-utility-1.0.xsd")
_PW_DIGEST_TYPE = ("http://docs.oasis-open.org/wss/2004/01/"
                   "oasis-200401-wss-username-token-profile-1.0#PasswordDigest")
_B64_ENCODING = ("http://docs.oasis-open.org/wss/2004/01/"
                 "oasis-200401-wss-soap-message-security-1.0#Base64Binary")


# --- pure builders ----------------------------------------------------------

def build_probe(message_id: Optional[str] = None) -> str:
    """The WS-Discovery Probe envelope for NetworkVideoTransmitter devices."""
    mid = message_id or f"uuid:{uuid.uuid4()}"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<e:Envelope xmlns:e="{_NS_SOAP}" xmlns:w="{_NS_WSA}" '
        f'xmlns:d="{_NS_WSD}" xmlns:dn="{_NS_DN}">'
        "<e:Header>"
        f"<w:MessageID>{mid}</w:MessageID>"
        '<w:To e:mustUnderstand="true">'
        "urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>"
        '<w:Action e:mustUnderstand="true">'
        "http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>"
        "</e:Header>"
        "<e:Body>"
        "<d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe>"
        "</e:Body></e:Envelope>"
    )


def password_digest(nonce: bytes, created: str, password: str) -> str:
    """The WS-Security PasswordDigest: base64(sha1(nonce + created + password))."""
    digest = hashlib.sha1(nonce + created.encode("utf-8")
                          + password.encode("utf-8")).digest()
    return base64.b64encode(digest).decode("ascii")


def _security_header(username: str, password: str,
                     nonce: Optional[bytes] = None,
                     created: Optional[str] = None) -> str:
    """A WS-Security UsernameToken header, or "" when no username is given."""
    if not username:
        return ""
    nonce = nonce if nonce is not None else uuid.uuid4().bytes
    created = created or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    b64_nonce = base64.b64encode(nonce).decode("ascii")
    digest = password_digest(nonce, created, password or "")
    return (
        f'<s:Header><Security xmlns="{_NS_WSSE}" '
        's:mustUnderstand="1"><UsernameToken>'
        f"<Username>{_esc(username)}</Username>"
        f'<Password Type="{_PW_DIGEST_TYPE}">{digest}</Password>'
        f'<Nonce EncodingType="{_B64_ENCODING}">{b64_nonce}</Nonce>'
        f'<Created xmlns="{_NS_WSU}">{created}</Created>'
        "</UsernameToken></Security></s:Header>"
    )


def _esc(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def build_get_profiles(username: str = "", password: str = "",
                       nonce: Optional[bytes] = None,
                       created: Optional[str] = None) -> str:
    """The GetProfiles SOAP request (optionally authenticated)."""
    header = _security_header(username, password, nonce, created)
    return (
        f'<s:Envelope xmlns:s="{_NS_SOAP}" xmlns:trt="{_NS_TRT}">'
        f"{header}<s:Body><trt:GetProfiles/></s:Body></s:Envelope>"
    )


def build_get_stream_uri(profile_token: str, username: str = "",
                         password: str = "", nonce: Optional[bytes] = None,
                         created: Optional[str] = None) -> str:
    """The GetStreamUri SOAP request for one profile (RTP-Unicast over RTSP)."""
    header = _security_header(username, password, nonce, created)
    return (
        f'<s:Envelope xmlns:s="{_NS_SOAP}" xmlns:trt="{_NS_TRT}" '
        f'xmlns:tt="{_NS_TT}">{header}<s:Body><trt:GetStreamUri>'
        "<trt:StreamSetup>"
        "<tt:Stream>RTP-Unicast</tt:Stream>"
        "<tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport>"
        "</trt:StreamSetup>"
        f"<trt:ProfileToken>{_esc(profile_token)}</trt:ProfileToken>"
        "</trt:GetStreamUri></s:Body></s:Envelope>"
    )


def build_device_call(name: str, username: str = "", password: str = "",
                      created: Optional[str] = None, inner: str = "") -> str:
    """A device-service request with no arguments beyond ``inner``."""
    header = _security_header(username, password, None, created)
    return (
        f'<s:Envelope xmlns:s="{_NS_SOAP}" xmlns:tds="{_NS_TDS}">'
        f"{header}<s:Body><tds:{name}>{inner}</tds:{name}></s:Body></s:Envelope>"
    )


def build_get_snapshot_uri(profile_token: str, username: str = "",
                           password: str = "", created: Optional[str] = None) -> str:
    """The GetSnapshotUri request for one profile."""
    header = _security_header(username, password, None, created)
    return (
        f'<s:Envelope xmlns:s="{_NS_SOAP}" xmlns:trt="{_NS_TRT}">'
        f"{header}<s:Body><trt:GetSnapshotUri>"
        f"<trt:ProfileToken>{_esc(profile_token)}</trt:ProfileToken>"
        "</trt:GetSnapshotUri></s:Body></s:Envelope>"
    )


# --- pure parsers -----------------------------------------------------------

def _local(tag: str) -> str:
    """The local name of a possibly-namespaced ``{ns}tag``."""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _findall_local(root, name: str) -> list:
    """Every descendant element whose local tag name is ``name``."""
    return [el for el in root.iter() if _local(el.tag) == name]


def _first_text(root, name: str) -> str:
    for el in _findall_local(root, name):
        if el.text and el.text.strip():
            return el.text.strip()
    return ""


def parse_probe_matches(xml_text) -> list:
    """Parse a WS-Discovery ProbeMatch reply into device dicts.

    Each dict is ``{xaddrs: [...], scopes: [...], types: str, urn: str,
    name: str, hardware: str}``. Names and hardware are read from the ONVIF
    scope URIs (``.../name/Foo``, ``.../hardware/Bar``). Returns [] on any parse
    error so a malformed reply from one device never breaks the sweep.
    """
    try:
        root = _ET.fromstring(xml_text)
    except Exception:  # noqa: BLE001 - a garbled reply is just skipped
        return []
    out = []
    for match in _findall_local(root, "ProbeMatch"):
        xaddrs = _first_text(match, "XAddrs")
        scopes = _first_text(match, "Scopes")
        types = _first_text(match, "Types")
        urn = _first_text(match, "Address")
        scope_list = scopes.split() if scopes else []
        out.append({
            "xaddrs": xaddrs.split() if xaddrs else [],
            "scopes": scope_list,
            "types": types,
            "urn": urn,
            "name": _scope_value(scope_list, "name"),
            "hardware": _scope_value(scope_list, "hardware"),
        })
    return out


def _scope_value(scopes: list, key: str) -> str:
    """Pull a value out of an ONVIF scope URI list (``onvif://.../key/value``)."""
    marker = f"/{key}/"
    for scope in scopes:
        idx = scope.find(marker)
        if idx != -1:
            from urllib.parse import unquote
            return unquote(scope[idx + len(marker):]).strip()
    return ""


def parse_profiles(xml_text) -> list:
    """Parse a GetProfiles reply into ``[{token, name, width, height, encoding}]``.

    Resolution is read from the VideoEncoderConfiguration's Resolution element.
    Returns [] on a parse error or a SOAP Fault.
    """
    try:
        root = _ET.fromstring(xml_text)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for prof in _findall_local(root, "Profiles"):
        token = prof.attrib.get("token") or prof.attrib.get("Token") or ""
        name = _first_text(prof, "Name")
        width = height = 0
        encoding = ""
        for res in _findall_local(prof, "Resolution"):
            w = _first_text(res, "Width")
            h = _first_text(res, "Height")
            if w.isdigit() and h.isdigit():
                width, height = int(w), int(h)
                break
        encoding = _first_text(prof, "Encoding")
        out.append({"token": token, "name": name, "width": width,
                    "height": height, "encoding": encoding,
                    "video_source": _first_text(prof, "SourceToken")})
    return out


def parse_stream_uri(xml_text) -> str:
    """Pull the RTSP URI out of a GetStreamUri reply, or "" on a fault/parse error."""
    try:
        root = _ET.fromstring(xml_text)
    except Exception:  # noqa: BLE001
        return ""
    return _first_text(root, "Uri")


def classify_profiles(profiles: list) -> dict:
    """Pick the main (highest resolution) and sub (lowest) profile tokens.

    Returns ``{"main": token|None, "sub": token|None}``. With a single profile,
    main is set and sub is None. Profiles missing a resolution sort as smallest
    so a real HD profile is preferred for main.
    """
    usable = [p for p in profiles if p.get("token")]
    if not usable:
        return {"main": None, "sub": None}

    def area(p) -> int:
        return int(p.get("width", 0)) * int(p.get("height", 0))

    ordered = sorted(usable, key=area)
    main = ordered[-1]["token"]
    sub = ordered[0]["token"] if len(ordered) > 1 else None
    return {"main": main, "sub": sub}


def group_by_source(profiles: list) -> list:
    """Split profiles into one list per video source, in the device's order.

    A camera has one source; a recorder has one per connected camera. Profiles
    that name no source are kept together as one.
    """
    groups: dict[str, list] = {}
    for prof in profiles:
        if prof.get("token"):
            groups.setdefault(prof.get("video_source") or "", []).append(prof)
    return list(groups.values())


def is_auth_fault(status: int, text: str) -> bool:
    """True when a reply says the login was missing or wrong.

    Cameras answer a bad login with 401, with 400 and a NotAuthorized fault, or
    with 200 or 500 and the same fault, so the body is read as well.
    """
    if status in (401, 403):
        return True
    low = (text or "")[:20_000].lower()
    return "fault" in low and ("notauthorized" in low or "not authorized" in low
                               or "failedauthentication" in low
                               or "authority failure" in low)


def parse_device_time(xml_text) -> Optional[datetime]:
    """The camera's clock (UTC) from GetSystemDateAndTime, or None."""
    try:
        root = _ET.fromstring(xml_text)
        utc = _findall_local(root, "UTCDateTime")
        if not utc:
            return None
        values = [int(_first_text(utc[0], part))
                  for part in ("Year", "Month", "Day", "Hour", "Minute", "Second")]
        return datetime(*values, tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001 - an odd clock is the same as none
        return None


def parse_media_xaddr(xml_text) -> str:
    """The media service address from GetCapabilities, or ""."""
    try:
        root = _ET.fromstring(xml_text)
    except Exception:  # noqa: BLE001
        return ""
    for media in _findall_local(root, "Media"):
        addr = _first_text(media, "XAddr")
        if addr:
            return addr
    return ""


def parse_device_information(xml_text) -> dict:
    """``{manufacturer, model, firmware}`` from GetDeviceInformation."""
    try:
        root = _ET.fromstring(xml_text)
    except Exception:  # noqa: BLE001
        return {}
    out = {"manufacturer": _first_text(root, "Manufacturer")[:80],
           "model": _first_text(root, "Model")[:80],
           "firmware": _first_text(root, "FirmwareVersion")[:80]}
    return {k: v for k, v in out.items() if v}


def pin_host(url: str, host: str) -> str:
    """``url`` with its host replaced by ``host`` and any login removed.

    Keeps the scheme, port, path and query. "" when ``url`` is not a usable
    http or rtsp address.
    """
    try:
        parts = urlsplit((url or "").strip())
        port = parts.port
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https", "rtsp") or not parts.hostname:
        return ""
    netloc = f"{host}:{port}" if port else host
    return urlunsplit((parts.scheme.lower(), netloc, parts.path, parts.query, ""))


def service_address(device: dict, sender: str) -> str:
    """The device service address to use for a ProbeMatch sent from ``sender``.

    A camera with several interfaces, or a link-local IPv6 one, lists addresses
    this host may not reach. The packet's own source address is one that works.
    """
    for addr in device.get("xaddrs") or []:
        pinned = pin_host(addr, sender)
        if pinned.startswith(("http://", "https://")):
            return pinned
    return f"http://{sender}/onvif/device_service"


# --- network ----------------------------------------------------------------

def _multicast_probe(probe: bytes, timeout: float, interface: str) -> list:
    """Send one probe out of ``interface`` ("" for the default) and collect
    ``(reply, sender)`` pairs until ``timeout``."""
    replies = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL,
                            struct.pack("b", 2))
            if interface:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF,
                                socket.inet_aton(interface))
                sock.bind((interface, 0))
            sock.sendto(probe, (_WSD_ADDR, _WSD_PORT))
            deadline = time.monotonic() + timeout
            resend_at = time.monotonic() + timeout / 3
            while (left := deadline - time.monotonic()) > 0:
                if resend_at and time.monotonic() >= resend_at:
                    # UDP: one lost packet must not lose a camera.
                    sock.sendto(probe, (_WSD_ADDR, _WSD_PORT))
                    resend_at = 0.0
                sock.settimeout(min(left, 0.5))
                try:
                    data, addr = sock.recvfrom(65535)
                except socket.timeout:
                    continue
                replies.append((data, addr[0]))
    except OSError:
        pass
    return replies


def ws_discovery(timeout: float = 3.0, interfaces: Optional[list] = None) -> list:
    """Multicast a WS-Discovery Probe and collect ProbeMatch replies.

    Probes every address in ``interfaces`` at once (a Pi on both Ethernet and
    Wi-Fi has two networks to ask), or the default route when none are given.
    Returns a de-duplicated list of device dicts (see ``parse_probe_matches``)
    with ``ip`` and a usable ``xaddr`` added. Never raises: a locked-down
    network degrades to "found none".
    """
    probe = build_probe().encode("utf-8")
    targets = list(interfaces or [""])[:8] or [""]
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        batches = list(pool.map(lambda i: _multicast_probe(probe, timeout, i), targets))
    devices: dict[str, dict] = {}
    for data, sender in (r for batch in batches for r in batch):
        for dev in parse_probe_matches(data):
            key = dev.get("urn") or sender
            if key not in devices:
                devices[key] = {**dev, "ip": sender,
                                "xaddr": service_address(dev, sender)}
    return list(devices.values())


_HEADERS = {"Content-Type": "application/soap+xml; charset=utf-8"}
_REJECTED = "The camera did not accept that username or password."


@lru_cache(maxsize=1)
def probe_client() -> httpx.Client:
    """One client for every unauthenticated probe.

    Each new client loads the system's certificate list, which on a Raspberry
    Pi costs more than the request; a sweep makes hundreds of them.
    """
    return httpx.Client(follow_redirects=False, trust_env=False,
                        limits=httpx.Limits(max_keepalive_connections=0))


def find_service(host: str, ports, timeout: float = 1.5) -> str:
    """The device service address on ``host``, asked directly, or "".

    Finds cameras a multicast search cannot reach: on another network, or from
    a container. Reading the clock needs no login, so no account is touched.
    """
    body = build_device_call("GetSystemDateAndTime")
    for port in ports:
        scheme = "https" if port in (443, 8443) else "http"
        url = f"{scheme}://{host}:{port}/onvif/device_service"
        try:
            reply = probe_client().post(url, content=body, headers=_HEADERS,
                                        timeout=timeout)
        except (httpx.HTTPError, httpx.InvalidURL, OSError):
            continue
        if "SystemDateAndTime" in reply.text[:20_000]:
            return url
    return ""


class _Session:
    """SOAP calls to one device with the login, clock offset and host applied."""

    def __init__(self, client: httpx.Client, host: str, username: str, password: str):
        self.client, self.host = client, host
        self.username, self.password = username, password
        self.offset = timedelta(0)
        self.digest = False

    def created(self) -> str:
        return (datetime.now(timezone.utc) + self.offset).strftime("%Y-%m-%dT%H:%M:%SZ")

    def post(self, url: str, body: str) -> httpx.Response:
        auth = (httpx.DigestAuth(self.username, self.password)
                if self.digest and self.username else None)
        resp = self.client.post(url, content=body, headers=_HEADERS, auth=auth)
        if (resp.status_code == 401 and self.username and not self.digest
                and "digest" in resp.headers.get("www-authenticate", "").lower()):
            self.digest = True
            return self.post(url, body)
        return resp

    def device(self, xaddr: str, name: str, inner: str = "",
               login: bool = True) -> httpx.Response:
        user, pw = (self.username, self.password) if login else ("", "")
        return self.post(xaddr, build_device_call(name, user, pw, self.created(), inner))


def _resolve(session: _Session, media: str, token: Optional[str]) -> Optional[str]:
    if not token:
        return None
    reply = session.post(media, build_get_stream_uri(
        token, session.username, session.password, created=session.created()))
    return pin_host(parse_stream_uri(reply.text), session.host) or None


def get_device(xaddr: str, username: str = "", password: str = "",
               timeout: float = 5.0) -> dict:
    """Read a device's identity and the streams of each of its cameras.

    ``xaddr`` is the device service URL. Returns ``{ok, device, channels,
    auth, error}``; each channel is ``{name, main_url, sub_url, snapshot_url,
    main_resolution, sub_resolution, main_codec, sub_codec}``. ``auth`` is True
    when the failure was the login. Never raises. Certificates are verified: a
    self-signed one is a per-camera choice made elsewhere.
    """
    host = urlsplit(xaddr or "").hostname or ""
    if not host:
        return {"ok": False, "auth": False, "error": "No device service address."}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            session = _Session(client, host, username, password)
            clock = parse_device_time(
                session.device(xaddr, "GetSystemDateAndTime", login=False).text)
            if clock is not None:
                session.offset = clock - datetime.now(timezone.utc)

            reply = session.device(xaddr, "GetCapabilities",
                                   "<tds:Category>Media</tds:Category>")
            if username and is_auth_fault(reply.status_code, reply.text):
                # One refusal is enough: a second try counts towards a lockout.
                return {"ok": False, "auth": True, "error": _REJECTED}
            media = pin_host(parse_media_xaddr(reply.text), host) or xaddr
            reply = session.post(media, build_get_profiles(
                username, password, created=session.created()))
            profiles = parse_profiles(reply.text)
            if not profiles:
                if is_auth_fault(reply.status_code, reply.text):
                    return {"ok": False, "auth": True,
                            "error": _REJECTED if username else
                            "This camera needs its username and password."}
                return {"ok": False, "auth": False,
                        "error": "The camera returned no video profiles."}
            device = parse_device_information(
                session.device(xaddr, "GetDeviceInformation").text)

            channels = []
            for group in group_by_source(profiles)[:MAX_CHANNELS]:
                picks = classify_profiles(group)
                by_token = {p["token"]: p for p in group}
                main_url = _resolve(session, media, picks["main"])
                if not main_url:
                    continue
                channel = {"name": "", "main_url": main_url,
                           "sub_url": _resolve(session, media, picks["sub"])}
                for role in ("main", "sub"):
                    prof = by_token.get(picks[role]) if channel[f"{role}_url"] else None
                    size = [prof["width"], prof["height"]] if prof and prof["width"] else None
                    codec = (prof or {}).get("encoding", "").upper().replace("JPEG", "MJPEG")
                    channel[f"{role}_resolution"] = size
                    channel[f"{role}_codec"] = codec if codec in (
                        "H264", "H265", "MJPEG") else None
                snap = session.post(media, build_get_snapshot_uri(
                    picks["main"], username, password, session.created()))
                url = pin_host(parse_stream_uri(snap.text), host)
                channel["snapshot_url"] = url if url.startswith("http") else None
                channels.append(channel)
    except (httpx.HTTPError, httpx.InvalidURL, OSError) as exc:
        return {"ok": False, "auth": False,
                "error": f"The camera did not answer over ONVIF ({exc.__class__.__name__})."}
    if not channels:
        return {"ok": False, "auth": False,
                "error": "The camera gave no stream address over ONVIF."}
    return {"ok": True, "auth": False, "device": device, "channels": channels,
            "error": ""}


def get_streams(xaddr: str, username: str = "", password: str = "",
                timeout: float = 5.0) -> dict:
    """The first camera's main and sub addresses, for callers that want one."""
    found = get_device(xaddr, username, password, timeout)
    if not found["ok"]:
        return {"ok": False, "error": found["error"]}
    first = found["channels"][0]
    return {"ok": True, "main_url": first["main_url"], "sub_url": first["sub_url"],
            "error": ""}
