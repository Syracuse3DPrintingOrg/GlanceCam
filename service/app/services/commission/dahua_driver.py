"""Setup of Dahua cameras, and the many brands they are sold under, over their
HTTP interface (configManager, userManager and magicBox).

These cameras answer "OK" to settings they then ignore, so what matters is read
back after it is set.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from .base import (Address, Driver, LoginRefused, NoAnswer, NotOffered, SetupError,
                   dst_rule, mask, posix_tz, utc_offset_minutes)

# NTP.TimeZone is a place in this list, not an offset (HTTP API, NTP settings).
_ZONES = (0, 60, 120, 180, 210, 240, 270, 300, 330, 345, 360, 390, 420, 480, 540, 570,
          600, 660, 720, 780, -60, -120, -180, -210, -240, -300, -360, -420, -480, -540,
          -600, -660, -720)
_PASSWORD = "Dahua cameras take 8 to 32 characters without ' \" ; : or &."


def parse_table(text: str) -> dict:
    """``{key: value}`` from the camera's ``table.Key=value`` lines. Pure."""
    out = {}
    for line in text.splitlines():
        key, eq, value = line.strip().partition("=")
        if eq:
            out[key.removeprefix("table.")] = value
    return out


def setup_state(init) -> str:
    """"new", "ready" or "" from the Init value a camera announces. Pure."""
    try:
        return {1: "new", 2: "ready"}.get(int(init) & 3, "")
    except (TypeError, ValueError):
        return ""


class DahuaDriver(Driver):
    name = "Dahua"

    def _get(self, path: str, **params) -> str:
        resp = self.call("GET", path, params=params)
        text = resp.text.strip()
        if resp.status_code == 403:
            raise LoginRefused("The camera did not accept that username or password.")
        if resp.status_code == 404:
            raise NotOffered("This camera does not offer that.")
        if resp.status_code >= 400 or text.lower().startswith("error"):
            raise SetupError(f"The camera refused: {' '.join(text.split())[:80] or 'no reason'}.")
        return text

    def _config(self, name: str) -> dict:
        return parse_table(self._get("/cgi-bin/configManager.cgi", action="getConfig", name=name))

    def _set(self, **values) -> None:
        params = {k.replace("__", "."): str(v) for k, v in values.items()}
        self._get("/cgi-bin/configManager.cgi", action="setConfig", **params)

    def _switch(self, name: str, on: bool) -> bool:
        """Set ``name.Enable``. True when that changed something."""
        key, want = f"{name}.Enable", "true" if on else "false"
        try:
            have = self._config(name).get(key)
        except (LoginRefused, NoAnswer):
            raise
        except SetupError:
            return False  # not on this model
        if have is None or have == want:
            return False
        self._set(**{key: want})
        if self._config(name).get(key) != want:
            raise SetupError(f"The camera did not keep the setting for {name}.")
        return True

    # -- a camera with no password yet
    def _outside(self, method: str, params, number: int) -> dict:
        try:
            resp = self.client.post(self.base + "/OutsideCmd", json={
                "method": method, "params": params, "id": number, "session": 0})
            data = resp.json()
        except httpx.HTTPError as exc:
            raise NoAnswer(f"The camera did not answer ({exc.__class__.__name__}).") from None
        except ValueError:
            raise NotOffered("This camera's first password has to be set on its own "
                             "page.") from None
        if not isinstance(data, dict) or data.get("result") is not True:
            raise SetupError("The camera did not take a first password. Set it on the "
                             "camera's own page.")
        return data.get("params") or {}

    def first_account(self, password: str) -> None:
        """Set the first password, the way the camera's own page does."""
        if not 8 <= len(password) <= 32 or re.search(r"['\";:&]", password):
            raise SetupError(_PASSWORD)
        state = self._outside("DevInit.getStatus", None, 1)
        if setup_state(state.get("Init")) != "new":
            raise SetupError("This camera already has a password.")
        from .crypt import seal_for_key
        public = str(self._outside("Security.getEncryptInfo", None, 1).get("pub") or "")
        try:
            self._outside("DevInit.setProtocolAgree", {"ProtocolEnable": True}, 2)
        except SetupError:
            pass  # only some firmware asks for it
        try:
            sealed = seal_for_key(json.dumps({
                "name": "admin", "pwd": password, "CellPhone": "", "Mail": ""}).encode(), public)
            # Cloud access off from the start.
            access = seal_for_key(b'{"NetAccess":0,"UpgradeCheck":2}', public)
        except (KeyError, ValueError):
            raise NotOffered("This camera's first password has to be set on its own "
                             "page.") from None
        self._outside("DevInit.account", sealed, 3)
        try:
            self._outside("DevInit.access", access, 4)
        except SetupError:
            pass
        self.username = "admin"
        self.signed_in_as(password)

    # -- the steps
    def info(self) -> dict:
        def value(action: str) -> str:
            try:
                text = self._get("/cgi-bin/magicBox.cgi", action=action)
            except LoginRefused:
                raise
            except SetupError:
                return ""
            return text.partition("=")[2].strip()[:80]
        model = value("getDeviceType")
        nic, table = self._nic()
        return {"maker": value("getVendor") or "Dahua", "model": model,
                "serial": value("getSerialNo"),
                "firmware": value("getSoftwareVersion").partition(",")[0],
                "mac": table.get(f"Network.{nic}.PhysicalAddress", "").lower()}

    def _nic(self) -> tuple:
        try:
            table = self._config("Network")
        except LoginRefused:
            raise
        except SetupError:
            table = {}
        return table.get("Network.DefaultInterface") or "eth0", table

    def accounts(self) -> list:
        table = parse_table(self._get("/cgi-bin/userManager.cgi", action="getUserInfoAll"))
        out = []
        for key, name in table.items():
            if m := re.fullmatch(r"users\[(\d+)\]\.Name", key):
                group = table.get(f"users[{m.group(1)}].Group", "")
                out.append({"name": name[:64], "level": {
                    "admin": "Administrator", "user": "Viewer"}.get(group, group[:32])})
        return out

    def set_password(self, new: str) -> None:
        if not 8 <= len(new) <= 32 or re.search(r"['\";:&]", new):
            raise SetupError(_PASSWORD)
        self._get("/cgi-bin/userManager.cgi", action="modifyPassword", name=self.username,
                  pwd=new, pwdOld=self.password)
        self.signed_in_as(new)

    def add_viewer(self, username: str, password: str) -> None:
        if any(u["name"] == username for u in self.accounts()):
            self._get("/cgi-bin/userManager.cgi", action="deleteUser", name=username)
        self._get("/cgi-bin/userManager.cgi", action="addUser", **{
            "user.Name": username, "user.Password": password, "user.Group": "user",
            "user.Sharable": "true", "user.Reserved": "false"})

    def set_clock(self, ntp: str, zone: str) -> str:
        rule = dst_rule(posix_tz(zone)) if zone else {}
        if zone:
            offset = utc_offset_minutes(zone)
            if offset in _ZONES:
                self._set(NTP__TimeZone=_ZONES.index(offset))
            dst = {"Locales.DSTEnable": "true" if rule else "false"}
            for key, name in (("start", "DSTStart"), ("end", "DSTEnd")):
                if rule:
                    month, week, day, hour = rule[key]
                    dst.update({f"Locales.{name}.Month": month, f"Locales.{name}.Hour": hour,
                                f"Locales.{name}.Week": -1 if week == 5 else week,
                                f"Locales.{name}.Day": day, f"Locales.{name}.Minute": 0})
            self._set(**dst)
        now = datetime.now(ZoneInfo(zone)) if zone else datetime.now()
        self._get("/cgi-bin/global.cgi", action="setCurrentTime",
                  time=now.strftime("%Y-%m-%d %H:%M:%S"))
        if not ntp:
            return "Set to this device's time."
        self._set(NTP__Address=ntp, NTP__Enable="true")
        if self._config("NTP").get("NTP.Address") != ntp:
            # Newer firmware keeps a list and ignores the single address.
            self._set(**{"NTP.ServerList[0].Address": ntp, "NTP.ServerList[0].Enable": "true"})
        return f"Time from {ntp}."

    def enable_streams(self) -> str:
        return "RTSP was off and is on now." if self._switch("RTSP", True) else ""

    def close_services(self) -> str:
        closed = [words for name, words in (("T2UServer", "cloud access"), ("UPnP", "UPnP"),
                                            ("Telnet", "Telnet"), ("SSHD", "SSH"))
                  if self._switch(name, False)]
        return f"Turned off: {', '.join(closed)}." if closed else "Nothing was on."

    def set_name(self, name: str) -> None:
        self._set(General__MachineName=name[:63])

    def set_address(self, address: Address) -> str:
        nic, _table = self._nic()
        values = {f"Network.{nic}.DhcpEnable": "true" if address.dhcp else "false"}
        if not address.dhcp:
            values.update({f"Network.{nic}.IPAddress": address.ip,
                           f"Network.{nic}.SubnetMask": mask(address.prefix)})
            if address.gateway:
                values[f"Network.{nic}.DefaultGateway"] = address.gateway
            if address.dns:
                values[f"Network.{nic}.DnsServers[0]"] = address.dns
        try:
            self._set(**values)
        except NoAnswer:
            pass  # it moved before it could answer
        return ""

    def restart(self) -> None:
        self._get("/cgi-bin/magicBox.cgi", action="reboot")
