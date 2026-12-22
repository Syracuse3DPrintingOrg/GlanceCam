"""Setup of Reolink cameras over their JSON interface (cgi-bin/api.cgi).

They leave the factory with every web and video port closed and an empty
password. The ports are opened first over the maker's own protocol, which the
reolink_aio library speaks; from there on the JSON interface does the rest.
"""
from __future__ import annotations

import asyncio
import copy
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from .base import (Address, Driver, LoginRefused, NoAnswer, NotOffered, SetupError,
                   dst_rule, mask, posix_tz, utc_offset_minutes)

_LOGIN_CODES = (-7, -27, -501, -502, -503, -505, -506)
_SESSION_OVER = -6


class _SessionOver(SetupError):
    """The camera forgot this session, not the login."""


_WORDS = {-505: "This camera has not been set up yet. Give it its first password in the "
                "Reolink app, then try again.",
          -105: "The camera asks for a pause between logins. Try again in a few minutes.",
          -506: "The camera has locked its account for a few minutes after too many logins.",
          -28: "The camera already has an account with that name.",
          -29: "The camera has no room for another account.",
          -9: "This camera does not offer that."}
# Outside this set the password works for setup and breaks in a stream address.
_SAFE = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@$*~_-+=!?.,:;'()[]")


def _check_password(password: str) -> None:
    if not 6 <= len(password) <= 31 or set(password) - _SAFE:
        raise SetupError("Reolink cameras take 6 to 31 characters: letters, digits and "
                         "@ $ * ~ _ - + = ! ? . , : ; ' ( ) [ ].")


def open_ports(host: str, username: str, password: str) -> None:
    """Switch on HTTP, RTSP and ONVIF on a camera that has them all closed."""
    try:
        from reolink_aio.api import Host
        from reolink_aio.baichuan.util import PortType
        from reolink_aio.exceptions import (CredentialsInvalidError, LoginError, ReolinkError)
    except ImportError:
        raise NotOffered("This camera's web port is off. Turn on HTTP and RTSP in the "
                         "Reolink app, then try again.") from None

    async def work() -> None:
        camera = Host(host, username, password, bc_only=True)
        try:
            await camera.baichuan.login()
            for port in (PortType.http, PortType.rtsp, PortType.onvif):
                await camera.baichuan.set_port_enabled(port, True)
        finally:
            try:
                await camera.baichuan.logout()
            except ReolinkError:
                pass

    try:
        asyncio.run(asyncio.wait_for(work(), 30))
    except CredentialsInvalidError:
        raise LoginRefused("The camera did not accept that username or password.") from None
    except (LoginError, ReolinkError, asyncio.TimeoutError, OSError) as exc:
        raise SetupError("The camera's web port is off and could not be turned on "
                         f"({exc.__class__.__name__}).") from None


class ReolinkDriver(Driver):
    name = "Reolink"

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.token = ""

    def _send(self, command: str, param: dict | None = None, action: int | None = None,
              token: str = "") -> dict:
        body: dict = {"cmd": command}
        if action is not None:
            body["action"] = action
        if param is not None:
            body["param"] = param
        params = {"cmd": command, **({"token": token} if token else {})}
        try:
            resp = self.client.post(f"{self.base}/cgi-bin/api.cgi", params=params, json=[body])
            reply = resp.json()
        except httpx.HTTPError as exc:
            if "CERTIFICATE_VERIFY_FAILED" in str(exc):
                raise SetupError("The camera's certificate is self-signed. Allow "
                                 "self-signed certificates to go on.") from None
            raise NoAnswer(f"The camera did not answer ({exc.__class__.__name__}).") from None
        except ValueError:
            raise SetupError("The camera's answer could not be read.") from None
        item = reply[0] if isinstance(reply, list) and reply and isinstance(reply[0], dict) else {}
        error = item.get("error")
        if item.get("code") or error or not item:
            code = (error or {}).get("rspCode")
            if code == _SESSION_OVER:
                raise _SessionOver("The camera ended the session.")
            if code in _LOGIN_CODES:
                raise LoginRefused(_WORDS.get(
                    code, "The camera did not accept that username or password."))
            if code in _WORDS:
                raise (NotOffered if code == -9 else SetupError)(_WORDS[code])
            detail = str((error or {}).get("detail") or "no reason")[:80]
            raise SetupError(f"The camera refused: {detail}.")
        return item.get("value") or {}

    def login(self) -> None:
        if {80, 443} & set(self.ports) or not self.ports:
            value = self._send("Login", {"User": {"Version": "0", "userName": self.username,
                                                  "password": self.password}})
        else:
            open_ports(self.host, self.username, self.password)
            for _ in range(10):  # the web server takes a moment to start
                time.sleep(1.5)
                try:
                    value = self._send("Login", {"User": {
                        "Version": "0", "userName": self.username, "password": self.password}})
                    break
                except NoAnswer:
                    continue
            else:
                raise NoAnswer("The camera's web port did not open.")
            self.ports = [80, 554, 8000]
        self.token = str((value.get("Token") or {}).get("name") or "")
        if not self.token:
            raise LoginRefused("The camera did not accept that username or password.")

    def do(self, command: str, param: dict | None = None, action: int | None = None) -> dict:
        if self.token:
            try:
                return self._send(command, param, action, self.token)
            except _SessionOver:
                pass  # they expire, and another program's login can push one out
        self.login()
        return self._send(command, param, action, self.token)

    def close(self) -> None:
        if self.token:
            try:  # the camera keeps only a handful of sessions
                self._send("Logout", {}, token=self.token)
            except SetupError:
                pass
        super().close()

    def info(self) -> dict:
        found = self.do("GetDevInfo").get("DevInfo") or {}
        try:
            link = self.do("GetLocalLink", action=1).get("LocalLink") or {}
        except LoginRefused:
            raise
        except SetupError:
            link = {}
        return {"maker": "Reolink", "model": str(found.get("model") or "")[:80],
                "serial": str(found.get("serial") or "")[:80],
                "firmware": str(found.get("firmVer") or "")[:80],
                "mac": str(link.get("mac") or "").lower()}

    def accounts(self) -> list:
        users = self.do("GetUser", action=1).get("User") or []
        return [{"name": str(u.get("userName") or "")[:64],
                 "level": {"admin": "Administrator", "guest": "Viewer"}.get(
                     u.get("level"), str(u.get("level") or "")[:32])}
                for u in users if isinstance(u, dict)]

    def set_password(self, new: str) -> None:
        _check_password(new)
        self.do("ModifyUser", {"User": {"userName": self.username, "newPassword": new,
                                        "oldPassword": self.password}}, action=0)
        self.signed_in_as(new)
        self.token = ""

    def add_viewer(self, username: str, password: str) -> None:
        _check_password(password)
        if any(u["name"] == username for u in self.accounts()):
            self.do("DelUser", {"User": {"userName": username}})
        self.do("AddUser", {"User": {"userName": username, "password": password,
                                     "level": "guest"}})

    def set_clock(self, ntp: str, zone: str) -> str:
        have = self.do("GetTime", action=1)
        settings = {k: copy.deepcopy(have[k]) for k in ("Dst", "Time") if k in have}
        clock = settings.setdefault("Time", {})
        if zone:
            # Seconds west of UTC: the camera counts the other way round.
            clock["timeZone"] = -utc_offset_minutes(zone) * 60
            rule = dst_rule(posix_tz(zone))
            dst = settings.setdefault("Dst", {})
            dst.update(enable=1 if rule else 0, offset=1)
            for key in ("start", "end") if rule else ():
                month, week, day, hour = rule[key]
                dst.update({f"{key}Mon": month, f"{key}Week": week, f"{key}Weekday": day,
                            f"{key}Hour": hour, f"{key}Min": 0, f"{key}Sec": 0})
        for _ in range(2):
            # A new zone and a new time in one call leave some firmware off by
            # the difference, which a second call corrects.
            now = datetime.now(ZoneInfo(zone)) if zone else datetime.now()
            clock.update(year=now.year, mon=now.month, day=now.day, hour=now.hour,
                         min=now.minute, sec=now.second)
            self.do("SetTime", settings, action=0)
            got = self.do("GetTime", action=1).get("Time") or {}
            try:
                shown = datetime(got["year"], got["mon"], got["day"], got["hour"], got["min"])
            except (KeyError, TypeError, ValueError):
                break
            if abs((shown - now.replace(tzinfo=None)).total_seconds()) < 180:
                break
        else:
            raise SetupError("The camera did not keep the time it was given.")
        if not ntp:
            return "Set to this device's time."
        self.do("SetNtp", {"Ntp": {"enable": 1, "server": ntp, "port": 123, "interval": 1440}},
                action=0)
        return f"Time from {ntp}."

    def enable_streams(self) -> str:
        ports = self.do("GetNetPort", action=1).get("NetPort") or {}
        off = [w for k, w in (("rtspEnable", "RTSP"), ("onvifEnable", "ONVIF"))
               if ports.get(k) == 0]
        if not off:
            return ""
        ports.update(rtspEnable=1, onvifEnable=1)
        self.do("SetNetPort", {"NetPort": ports}, action=0)
        self.token = ""  # changing the ports ends every session
        time.sleep(3)
        return f"Turned on: {' and '.join(off)}."

    def close_services(self) -> str:
        closed = []
        for read, write, key, words in (("GetP2p", "SetP2p", "P2p", "cloud access"),
                                        ("GetUpnp", "SetUpnp", "Upnp", "UPnP")):
            try:
                if (self.do(read, action=1).get(key) or {}).get("enable") == 1:
                    self.do(write, {key: {"enable": 0}}, action=0)
                    closed.append(words)
            except LoginRefused:
                raise
            except NotOffered:
                continue
        return f"Turned off: {', '.join(closed)}." if closed else "Nothing was on."

    def set_name(self, name: str) -> None:
        self.do("SetDevName", {"DevName": {"name": name[:31]}}, action=0)

    def set_address(self, address: Address) -> str:
        link = self.do("GetLocalLink", action=1).get("LocalLink") or {}
        static = dict(link.get("static") or {})
        dns = dict(link.get("dns") or {})
        if not address.dhcp:
            static.update(ip=address.ip, mask=mask(address.prefix),
                          gateway=address.gateway or static.get("gateway") or "")
            if address.dns:
                dns.update(auto=0, dns1=address.dns, dns2=dns.get("dns2") or address.dns)
        param = {"type": "DHCP" if address.dhcp else "Static", "static": static, "dns": dns}
        try:
            self.do("SetLocalLink", {"LocalLink": param}, action=0)
        except NoAnswer:
            pass
        self.token = ""
        return ""

    def restart(self) -> None:
        self.do("Reboot")
        self.token = ""
