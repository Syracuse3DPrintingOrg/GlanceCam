"""Setup over ONVIF's device service, which most makers' cameras offer.

Requests follow the ONVIF device management schema (devicemgmt.wsdl, onvif.xsd)
in its own element order, since many cameras read them strictly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from ..discovery import lanscan, onvif
from .base import (Address, Driver, LoginRefused, NoAnswer, NotOffered, SetupError,
                   posix_tz)

_esc = onvif._esc

# What a refused change says, in the words of the ONVIF fault codes.
_FAULTS = (
    ("passwordtoolong", "The camera takes a shorter password than this one."),
    ("passwordtooweak", "The camera wants a stronger password than this one."),
    ("ter:password", "The camera wants a stronger password than this one."),
    ("usernameclash", "The camera already has an account with that name."),
    ("usernametoolong", "The camera takes a shorter username than this one."),
    ("usernametooshort", "The camera takes a longer username than this one."),
    ("toomanyusers", "The camera has no room for another account."),
    ("fixeduser", "The camera does not let this account be changed here."),
    ("actionnotsupported", ""),
    ("notsupported", ""),
)


def fault(text: str) -> tuple:
    """``(words, unsupported)`` for a SOAP fault, or ("", False). Pure."""
    low = text[:20_000].lower()
    if "fault>" not in low:
        return "", False
    for code, words in _FAULTS:
        if code in low:
            return words or "The camera does not offer that over ONVIF.", not words
    try:
        root = onvif._ET.fromstring(text)
        reason = onvif._first_text(root, "Text")
    except Exception:  # noqa: BLE001 - a fault that does not parse is still one
        reason = ""
    return f"The camera refused{f': {reason[:120]}' if reason else '.'}", False


def parse_users(xml_text: str) -> list:
    try:
        root = onvif._ET.fromstring(xml_text)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for user in onvif._findall_local(root, "User"):
        name = onvif._first_text(user, "Username")
        if name:
            out.append({"name": name[:64],
                        "level": onvif._first_text(user, "UserLevel")[:32]})
    return out


def parse_interface(xml_text: str) -> dict:
    """``{token, mac, ip, prefix, dhcp}`` of the first enabled interface."""
    try:
        root = onvif._ET.fromstring(xml_text)
    except Exception:  # noqa: BLE001
        return {}
    for nic in onvif._findall_local(root, "NetworkInterfaces"):
        if onvif._first_text(nic, "Enabled").lower() == "false":
            continue
        config = next(iter(onvif._findall_local(nic, "Config")), None)
        out = {"token": nic.attrib.get("token", ""),
               "mac": onvif._first_text(nic, "HwAddress"), "ip": "", "prefix": 24,
               "dhcp": config is not None and onvif._first_text(config, "DHCP").lower() == "true"}
        if config is not None:
            for kind in (("FromDHCP", "Manual") if out["dhcp"] else ("Manual", "FromDHCP")):
                found = next(iter(onvif._findall_local(config, kind)), None)
                if found is not None and onvif._first_text(found, "Address"):
                    out["ip"] = onvif._first_text(found, "Address")
                    size = onvif._first_text(found, "PrefixLength")
                    out["prefix"] = int(size) if size.isdigit() else 24
                    break
        return out
    return {}


def _host_element(kind: str, value: str) -> str:
    """The NetworkHost fields for a server given by name or address."""
    if value.replace(".", "").isdigit() and value.count(".") == 3:
        return f"<tds:{kind}><tt:Type>IPv4</tt:Type><tt:IPv4Address>{_esc(value)}" \
               f"</tt:IPv4Address></tds:{kind}>"
    return f"<tds:{kind}><tt:Type>DNS</tt:Type><tt:DNSname>{_esc(value)}</tt:DNSname></tds:{kind}>"


def clock_body(ntp: str, zone: str, now: datetime) -> str:
    """The SetSystemDateAndTime fields. Pure."""
    rule = posix_tz(zone) if zone else ""
    body = (f"<tds:DateTimeType>{'NTP' if ntp else 'Manual'}</tds:DateTimeType>"
            f"<tds:DaylightSavings>{'true' if ',' in rule else 'false'}</tds:DaylightSavings>")
    if rule:
        body += f"<tds:TimeZone><tt:TZ>{_esc(rule)}</tt:TZ></tds:TimeZone>"
    if not ntp:
        body += (f"<tds:UTCDateTime><tt:Time><tt:Hour>{now.hour}</tt:Hour>"
                 f"<tt:Minute>{now.minute}</tt:Minute><tt:Second>{now.second}</tt:Second></tt:Time>"
                 f"<tt:Date><tt:Year>{now.year}</tt:Year><tt:Month>{now.month}</tt:Month>"
                 f"<tt:Day>{now.day}</tt:Day></tt:Date></tds:UTCDateTime>")
    return body


def address_body(token: str, address: Address) -> str:
    """The SetNetworkInterfaces fields. Pure."""
    manual = "" if address.dhcp else (
        f"<tt:Manual><tt:Address>{_esc(address.ip)}</tt:Address>"
        f"<tt:PrefixLength>{int(address.prefix)}</tt:PrefixLength></tt:Manual>")
    return (f"<tds:InterfaceToken>{_esc(token)}</tds:InterfaceToken><tds:NetworkInterface>"
            f"<tt:Enabled>true</tt:Enabled><tt:IPv4><tt:Enabled>true</tt:Enabled>{manual}"
            f"<tt:DHCP>{'true' if address.dhcp else 'false'}</tt:DHCP></tt:IPv4>"
            "</tds:NetworkInterface>")


class OnvifDriver(Driver):
    name = "ONVIF"

    def __init__(self, *args, xaddr: str = "", **kw):
        super().__init__(*args, **kw)
        self.xaddr = xaddr
        self._interface: dict = {}
        self._start_session()

    def _start_session(self) -> None:
        self.session = onvif._Session(self.client, self.host, self.username, self.password)

    @classmethod
    def find(cls, host: str, ports: list) -> str:
        """The device service address, or "" when the camera has none."""
        return onvif.find_service(host, [p for p in lanscan.ONVIF_PORTS if p in ports]
                                  + [p for p in (443,) if p in ports], 3.0)

    def request(self, name: str, inner: str = "", login: bool = True) -> str:
        user, pw = (self.username, self.password) if login else ("", "")
        body = onvif.build_device_call(name, user, pw, self.session.created(), inner)
        body = body.replace("<s:Envelope ", f'<s:Envelope xmlns:tt="{onvif._NS_TT}" ', 1)
        try:
            resp = self.session.post(self.xaddr, body)
        except (httpx.HTTPError, httpx.InvalidURL, OSError) as exc:
            if "CERTIFICATE_VERIFY_FAILED" in str(exc):
                raise SetupError("The camera's certificate is self-signed. Allow "
                                 "self-signed certificates to go on.") from None
            raise NoAnswer(f"The camera did not answer ({exc.__class__.__name__}).") from None
        if onvif.is_auth_fault(resp.status_code, resp.text):
            raise LoginRefused("The camera did not accept that username or password "
                               "over ONVIF.")
        words, unsupported = fault(resp.text)
        if unsupported:
            raise NotOffered(words)
        if words or resp.status_code >= 400:
            raise SetupError(words or f"The camera answered with error {resp.status_code}.")
        return resp.text

    def sync_clock(self) -> None:
        """Read the camera's clock first: a login carries the time."""
        clock = onvif.parse_device_time(self.request("GetSystemDateAndTime", login=False))
        self.session.offset = (clock - datetime.now(timezone.utc)) if clock else timedelta(0)

    def info(self) -> dict:
        self.sync_clock()
        text = self.request("GetDeviceInformation")
        found = onvif.parse_device_information(text)
        root = onvif._ET.fromstring(text)
        serial = onvif._first_text(root, "SerialNumber")[:80]
        try:
            self._interface = parse_interface(self.request("GetNetworkInterfaces"))
        except SetupError:
            self._interface = {}
        return {"maker": found.get("manufacturer", ""), "model": found.get("model", ""),
                "firmware": found.get("firmware", ""), "serial": serial,
                "mac": self._interface.get("mac", "")}

    def accounts(self) -> list:
        return parse_users(self.request("GetUsers"))

    def _user(self, name: str, password: str, level: str) -> str:
        return (f"<tds:User><tt:Username>{_esc(name)}</tt:Username>"
                f"<tt:Password>{_esc(password)}</tt:Password>"
                f"<tt:UserLevel>{level}</tt:UserLevel></tds:User>")

    def _replace_password(self, name: str, password: str, level: str) -> None:
        self.request("SetUser", self._user(name, password, level))

    def set_password(self, new: str) -> None:
        self._replace_password(self.username, new, "Administrator")
        self.signed_in_as(new)
        self._start_session()
        self.sync_clock()

    def add_viewer(self, username: str, password: str) -> None:
        if any(u["name"] == username for u in self.accounts()):
            self._replace_password(username, password, "User")
        else:
            self.request("CreateUsers", self._user(username, password, "User"))

    def set_clock(self, ntp: str, zone: str) -> str:
        if ntp:
            try:
                self.request("SetNTP", "<tds:FromDHCP>false</tds:FromDHCP>"
                             + _host_element("NTPManual", ntp))
            except NotOffered:
                ntp = ""  # no time server support: set the time itself instead
        self.request("SetSystemDateAndTime", clock_body(ntp, zone, datetime.now(timezone.utc)))
        self.sync_clock()
        return f"Time from {ntp}." if ntp else "Set to this device's time."

    def set_name(self, name: str) -> None:
        self.request("SetHostname", f"<tds:Name>{_esc(hostname(name))}</tds:Name>")

    def set_address(self, address: Address) -> str:
        nic = self._interface or parse_interface(self.request("GetNetworkInterfaces"))
        if not nic.get("token"):
            raise NotOffered("The camera did not say which network port it has.")
        if not address.dhcp:
            if address.gateway:
                self.request("SetNetworkDefaultGateway",
                             f"<tds:IPv4Address>{_esc(address.gateway)}</tds:IPv4Address>")
            if address.dns:
                self.request("SetDNS", "<tds:FromDHCP>false</tds:FromDHCP><tds:DNSManual>"
                             f"<tt:Type>IPv4</tt:Type><tt:IPv4Address>{_esc(address.dns)}"
                             "</tt:IPv4Address></tds:DNSManual>")
        reply = self.request("SetNetworkInterfaces", address_body(nic["token"], address))
        if "true" in onvif._first_text(onvif._ET.fromstring(reply), "RebootNeeded").lower():
            self.restart()
            return "The camera restarts to use it."
        return ""

    def restart(self) -> None:
        self.request("SystemReboot")


def hostname(name: str) -> str:
    """A camera's name as a host name: letters, digits and hyphens."""
    out = "".join(c if c.isascii() and c.isalnum() else "-" for c in name).strip("-")
    while "--" in out:
        out = out.replace("--", "-")
    return out[:63].strip("-") or "camera"
