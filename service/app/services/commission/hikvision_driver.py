"""Setup of Hikvision cameras, and the brands built on them, over ISAPI.

A new camera is inactive: it answers nothing until it has been given a first
password, which is sent under a key agreed on for that moment (crypt.py).
"""
from __future__ import annotations

import re
from datetime import datetime
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import httpx

from ..discovery import onvif
from .base import (Address, Driver, LoginRefused, NoAnswer, NotOffered, SetupError,
                   dst_rule, mask, posix_tz, utc_offset_minutes)

_XML = {"Content-Type": "application/xml; charset=utf-8"}
_WORDS = (
    ("riskpassword", "The camera wants a stronger password than this one."),
    ("userpwdlenunder8", "The camera wants 8 to 16 characters of at least two kinds."),
    ("userpwdname", "The password must not contain the username."),
    ("hasactivated", "This camera already has a password."),
    ("notactivated", "This camera has no password yet."),
    ("conflictipv4address", "Another device already uses that address."),
    ("badipv4address", "The camera does not accept that address."),
    ("badnetmask", "The camera does not accept that network size."),
)
_PASSWORD = "Hikvision cameras take 8 to 16 characters."


def text_of(xml_text: str, name: str) -> str:
    """The first element called ``name``, whatever its namespace. Pure."""
    try:
        return onvif._first_text(onvif._ET.fromstring(xml_text), name)
    except Exception:  # noqa: BLE001 - not XML, or cut short
        return ""


def zone_text(zone: str) -> str:
    """A zone as these cameras write it, or "". Pure but for the zone files.

    ``CST+5:00:00DST01:00:00,M3.2.0/02:00:00,M11.1.0/02:00:00``: the sign counts
    west of UTC, and the letters mean nothing.
    """
    if not zone:
        return ""
    offset = utc_offset_minutes(zone)
    west = abs(offset)
    text = f"CST{'-' if offset > 0 else '+'}{west // 60}:{west % 60:02d}:00"
    rule = dst_rule(posix_tz(zone))
    if rule:
        dates = [f"M{m}.{w}.{d}/{h:02d}:00:00" for m, w, d, h in (rule["start"], rule["end"])]
        text += f"DST01:00:00,{dates[0]},{dates[1]}"
    return text


class HikvisionDriver(Driver):
    name = "Hikvision"

    def _ask(self, method: str, path: str, body: str = "") -> str:
        kw = {"content": f'<?xml version="1.0" encoding="UTF-8"?>{body}'.encode(),
              "headers": _XML} if body else {}
        try:
            resp = self.client.request(method, self.base + path, auth=self.auth(), **kw)
        except httpx.HTTPError as exc:
            if "CERTIFICATE_VERIFY_FAILED" in str(exc):
                raise SetupError("The camera's certificate is self-signed. Allow "
                                 "self-signed certificates to go on.") from None
            raise NoAnswer(f"The camera did not answer ({exc.__class__.__name__}).") from None
        text = resp.text
        if resp.status_code == 401:
            if text_of(text, "lockStatus").startswith("lock"):
                raise LoginRefused("The camera has locked its account for a while after too "
                                   "many logins.")
            raise LoginRefused("The camera did not accept that username or password.")
        code = text_of(text, "statusCode")
        sub = text_of(text, "subStatusCode").lower()
        if resp.status_code < 400 and code in ("", "0", "1", "7"):
            self.needs_restart = self.needs_restart or code == "7"
            return text
        for key, words in _WORDS:
            if key in sub:
                raise SetupError(words)
        if resp.status_code == 404 or "notsupport" in sub or "invalidoperation" in sub:
            raise NotOffered("This camera does not offer that.")
        raise SetupError(f"The camera refused: {sub or f'error {resp.status_code}'}.")

    needs_restart = False

    # -- a camera with no password yet
    def first_account(self, password: str) -> None:
        if not 8 <= len(password) <= 16:
            raise SetupError(_PASSWORD)
        try:
            from .crypt import Challenge
        except ImportError:
            raise NotOffered("This camera's first password has to be set on its own page.") from None
        exchange = Challenge()
        answer = self._ask("POST", "/ISAPI/Security/challenge",
                           f"<PublicKey><key>{exchange.public()}</key></PublicKey>")
        try:
            sealed = exchange.seal(text_of(answer, "key"), password)
        except ValueError:
            raise SetupError("The camera's answer could not be read. Set its first password on "
                             "its own page.") from None
        self._ask("PUT", "/ISAPI/System/activate",
                  f"<ActivateInfo><password>{sealed}</password></ActivateInfo>")
        if text_of(self._ask("GET", "/SDK/activateStatus"), "Activated").lower() == "false":
            raise SetupError("The camera did not take the first password.")
        self.username = "admin"
        self.signed_in_as(password)

    # -- the steps
    def info(self) -> dict:
        text = self._ask("GET", "/ISAPI/System/deviceInfo")
        build = text_of(text, "firmwareReleasedDate")
        return {"maker": text_of(text, "manufacturer")[:80].title() or "Hikvision",
                "model": text_of(text, "model")[:80],
                "serial": text_of(text, "serialNumber")[:80],
                "firmware": " ".join(x for x in (text_of(text, "firmwareVersion"), build) if x)[:80],
                "mac": text_of(text, "macAddress").lower()}

    def _users(self) -> list:
        try:
            root = onvif._ET.fromstring(self._ask("GET", "/ISAPI/Security/users"))
        except SetupError:
            raise
        except Exception:  # noqa: BLE001
            return []
        return [{"id": onvif._first_text(u, "id"), "name": onvif._first_text(u, "userName")[:64],
                 "level": onvif._first_text(u, "userLevel")[:32]}
                for u in onvif._findall_local(root, "User")]

    def accounts(self) -> list:
        return [{"name": u["name"], "level": u["level"]} for u in self._users() if u["name"]]

    def _user_body(self, number: str, name: str, password: str, level: str) -> str:
        return (f"<User><id>{escape(number)}</id><userName>{escape(name)}</userName>"
                f"<password>{escape(password)}</password><userLevel>{level}</userLevel>"
                f"<loginPassword>{escape(self.password)}</loginPassword></User>")

    def set_password(self, new: str) -> None:
        if not 8 <= len(new) <= 16:
            raise SetupError(_PASSWORD)
        number = next((u["id"] for u in self._users() if u["name"] == self.username), "1")
        self._ask("PUT", f"/ISAPI/Security/users/{int(number)}",
                  self._user_body(number, self.username, new, "Administrator"))
        self.signed_in_as(new)

    def add_viewer(self, username: str, password: str) -> None:
        if not 8 <= len(password) <= 16:
            raise SetupError(_PASSWORD)
        have = next((u for u in self._users() if u["name"] == username), None)
        if have:
            self._ask("PUT", f"/ISAPI/Security/users/{int(have['id'])}",
                      self._user_body(have["id"], username, password, "Viewer"))
        else:
            self._ask("POST", "/ISAPI/Security/users",
                      self._user_body("0", username, password, "Viewer"))

    def set_clock(self, ntp: str, zone: str) -> str:
        if ntp:
            by_ip = bool(re.fullmatch(r"\d+(\.\d+){3}", ntp))
            kind, tag = ("ipaddress", "ipAddress") if by_ip else ("hostname", "hostName")
            self._ask("PUT", "/ISAPI/System/time/ntpServers/1",
                      f"<NTPServer><id>1</id><addressingFormatType>{kind}</addressingFormatType>"
                      f"<{tag}>{escape(ntp)}</{tag}><portNo>123</portNo>"
                      "<synchronizeInterval>60</synchronizeInterval></NTPServer>")
        now = datetime.now(ZoneInfo(zone)) if zone else datetime.now()
        local = "" if ntp else f"<localTime>{now.strftime('%Y-%m-%dT%H:%M:%S')}</localTime>"
        where = f"<timeZone>{zone_text(zone)}</timeZone>" if zone else ""
        self._ask("PUT", "/ISAPI/System/time",
                  f"<Time><timeMode>{'NTP' if ntp else 'manual'}</timeMode>{local}{where}</Time>")
        return f"Time from {ntp}." if ntp else "Set to this device's time."

    def enable_streams(self) -> str:
        return ""  # RTSP is always on

    def close_services(self) -> str:
        closed = []
        for path, tag, words in (("EZVIZ", "EZVIZ", "cloud access"), ("UPnP", "UPnP", "UPnP"),
                                 ("ssh", "SSH", "SSH"), ("telnetd", "Telnetd", "Telnet")):
            try:
                if text_of(self._ask("GET", f"/ISAPI/System/Network/{path}"),
                           "enabled").lower() == "true":
                    self._ask("PUT", f"/ISAPI/System/Network/{path}",
                              f"<{tag}><enabled>false</enabled></{tag}>")
                    closed.append(words)
            except (LoginRefused, NoAnswer):
                raise
            except SetupError:
                continue  # not on this model
        return f"Turned off: {', '.join(closed)}." if closed else "Nothing was on."

    def set_name(self, name: str) -> None:
        text = self._ask("GET", "/ISAPI/System/deviceInfo")
        body = re.sub(r"(<deviceName>).*?(</deviceName>)",
                      lambda m: m.group(1) + escape(name[:32]) + m.group(2), text, count=1, flags=re.S)
        self._ask("PUT", "/ISAPI/System/deviceInfo", re.sub(r"^\s*<\?xml.*?\?>\s*", "", body))

    def set_address(self, address: Address) -> str:
        body = "<IPAddress><ipVersion>v4</ipVersion>"
        if address.dhcp:
            body += "<addressingType>dynamic</addressingType>"
        else:
            body += (f"<addressingType>static</addressingType><ipAddress>{address.ip}</ipAddress>"
                     f"<subnetMask>{mask(address.prefix)}</subnetMask>")
            for tag, value in (("DefaultGateway", address.gateway), ("PrimaryDNS", address.dns)):
                if value:
                    body += f"<{tag}><ipAddress>{value}</ipAddress></{tag}>"
        self.needs_restart = False
        try:
            self._ask("PUT", "/ISAPI/System/Network/interfaces/1/ipAddress", body + "</IPAddress>")
        except NoAnswer:
            return ""  # it moved before it could answer
        if self.needs_restart:
            self.restart()
            return "The camera restarts to use it."
        return ""

    def restart(self) -> None:
        self._ask("PUT", "/ISAPI/System/reboot")
