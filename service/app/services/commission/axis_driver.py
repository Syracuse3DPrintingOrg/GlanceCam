"""Setup of Axis cameras over VAPIX.

A new Axis camera has no account at all: the first one is made without a login
(pwdgrp.cgi), and until AXIS OS 11.6 it has to be called root. ONVIF accounts
are separate and are made afterwards.
"""
from __future__ import annotations

from typing import Optional

import httpx

from ..discovery import onvif
from .base import Address, Driver, LoginRefused, NotOffered, SetupError, posix_tz
from .onvif_driver import hostname

FIRST_USER = "root"


def state(host: str, client: httpx.Client, base: str) -> dict:
    """``{setup: bool, policy, model, serial, firmware}`` without a login, or {}
    when this is not an Axis camera that answers these calls."""
    out: dict = {}
    try:
        got = client.post(f"{base}/axis-cgi/systemready.cgi", json={
            "apiVersion": "1.1", "method": "systemready", "params": {"timeout": 5}})
        data = got.json().get("data") or {}
        out = {"setup": data.get("needsetup") == "yes",
               "policy": str(data.get("passphrasepolicy") or "")}
        got = client.post(f"{base}/axis-cgi/basicdeviceinfo.cgi", json={
            "apiVersion": "1.0", "method": "getAllUnrestrictedProperties"})
        props = (got.json().get("data") or {}).get("propertyList") or {}
        out.update(model=str(props.get("ProdShortName") or "")[:80],
                   serial=str(props.get("SerialNumber") or "")[:80],
                   firmware=str(props.get("Version") or "")[:80])
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, AttributeError, OSError):
        pass
    return out


class AxisDriver(Driver):
    name = "Axis"

    def _users(self, **fields) -> str:
        # In the body, not the address: addresses end up in logs.
        text = self.call("POST", "/axis-cgi/pwdgrp.cgi", data=fields).text
        if "error" in text.lower():
            if "password" in text.lower():
                raise SetupError("The camera wants a stronger password than this one. Newer "
                                 "Axis cameras ask for 15 characters, or 12 with upper and "
                                 "lower case, a number and a symbol.")
            raise SetupError(f"The camera refused: {' '.join(text.split())[:120]}")
        return text

    def _json(self, path: str, method: str, params: Optional[dict] = None) -> dict:
        body = {"apiVersion": "1.0", "method": method}
        if params is not None:
            body["params"] = params
        resp = self.call("POST", path, json=body)
        if resp.status_code == 404:
            raise NotOffered("This camera's firmware does not offer that.")
        try:
            data = resp.json()
        except ValueError:
            raise SetupError("The camera's answer could not be read.") from None
        if data.get("error"):
            words = str((data["error"] or {}).get("message") or "")[:120]
            raise SetupError(f"The camera refused: {words}")
        return data.get("data") or {}

    def first_account(self, password: str) -> None:
        """Make the first administrator on a camera that has none."""
        self.username, self._auth = "", None
        self._users(action="add", user=FIRST_USER, pwd=password, grp="root",
                    sgrp="admin:operator:viewer:ptz")
        self.username = FIRST_USER
        self.signed_in_as(password)

    def info(self) -> dict:
        data = self._json("/axis-cgi/basicdeviceinfo.cgi", "getAllProperties")
        props = data.get("propertyList") or {}
        serial = str(props.get("SerialNumber") or "")
        mac = ":".join(serial[i:i + 2] for i in range(0, 12, 2)) if len(serial) == 12 else ""
        return {"maker": "Axis", "model": str(props.get("ProdShortName") or "")[:80],
                "serial": serial[:80], "firmware": str(props.get("Version") or "")[:80],
                "mac": mac}

    def accounts(self) -> list:
        text = self.call("GET", "/axis-cgi/pwdgrp.cgi", params={"action": "get"}).text
        groups = {}
        for line in text.splitlines():
            key, eq, names = line.partition("=")
            if eq:
                groups[key.strip()] = [n for n in names.strip().strip('"').split(",") if n]
        names = dict.fromkeys(groups.get("admin", []), "Administrator")
        for name in groups.get("operator", []):
            names.setdefault(name, "Operator")
        for name in groups.get("viewer", []):
            names.setdefault(name, "Viewer")
        return [{"name": n[:64], "level": level} for n, level in names.items()]

    def set_password(self, new: str) -> None:
        self._users(action="update", user=self.username, pwd=new)
        self.signed_in_as(new)

    def add_viewer(self, username: str, password: str) -> None:
        if not (username.isascii() and username.isalnum() and len(username) <= 14):
            raise SetupError("Axis account names are up to 14 letters and digits.")
        if any(u["name"] == username for u in self.accounts()):
            self._users(action="update", user=username, pwd=password)
        else:
            self._users(action="add", user=username, pwd=password, grp="users",
                        sgrp="viewer", comment="GlanceCam")
        self._onvif_user(username, password)

    def _onvif_user(self, username: str, password: str) -> None:
        body = (f'<s:Envelope xmlns:s="{onvif._NS_SOAP}" xmlns:tds="{onvif._NS_TDS}" '
                f'xmlns:tt="{onvif._NS_TT}"><s:Body><tds:CreateUsers><tds:User>'
                f"<tt:Username>{onvif._esc(username)}</tt:Username>"
                f"<tt:Password>{onvif._esc(password)}</tt:Password>"
                "<tt:UserLevel>User</tt:UserLevel></tds:User></tds:CreateUsers>"
                "</s:Body></s:Envelope>")
        try:
            self.call("POST", "/vapix/services", content=body, headers=onvif._HEADERS)
        except SetupError:
            pass  # streams are read over RTSP either way

    def set_clock(self, ntp: str, zone: str) -> str:
        if zone:
            try:
                self._json("/axis-cgi/time.cgi", "setTimeZone", {"timeZone": zone})
            except LoginRefused:
                raise
            except SetupError:
                self._params(Time__POSIXTimeZone=posix_tz(zone))
        if not ntp:
            raise NotOffered("Axis cameras take their time from a server. Enter one in the "
                             "profile.")
        try:
            self._json("/axis-cgi/ntp.cgi", "setNTPClientConfiguration", {
                "enabled": True, "serversSource": "static", "staticServers": [ntp]})
        except LoginRefused:
            raise
        except SetupError:
            self._params(Time__NTP__Server=ntp, Time__SyncSource="NTP", Time__ObtainFromDHCP="no")
        return f"Time from {ntp}."

    def _params(self, **values) -> None:
        params = {"action": "update", **{k.replace("__", "."): v for k, v in values.items() if v}}
        text = self.call("GET", "/axis-cgi/param.cgi", params=params).text
        if "OK" not in text:
            raise SetupError(f"The camera refused: {' '.join(text.split())[:120]}")

    def _port(self) -> str:
        devices = self._json("/axis-cgi/network_settings.cgi", "getNetworkInfo").get("devices")
        return str((devices or [{}])[0].get("name") or "eth0")

    def set_name(self, name: str) -> None:
        self._json("/axis-cgi/network_settings.cgi", "setHostnameConfiguration",
                   {"useDhcpHostname": False, "staticHostname": hostname(name)})

    def set_address(self, address: Address) -> str:
        port = self._port()
        if address.dhcp:
            params: dict = {"deviceName": port, "configurationMode": "dhcp"}
        else:
            if address.dns:
                self._json("/axis-cgi/network_settings.cgi", "setResolverConfiguration", {
                    "useDhcpResolverInfo": False, "staticNameServers": [address.dns]})
            params = {"deviceName": port, "configurationMode": "static",
                      "staticAddressConfigurations": [
                          {"address": address.ip, "prefixLength": address.prefix}]}
            if address.gateway:
                params["staticDefaultRouter"] = address.gateway
        self._json("/axis-cgi/network_settings.cgi", "setIPv4AddressConfiguration", params)
        return ""

    def restart(self) -> None:
        try:
            self._json("/axis-cgi/firmwaremanagement.cgi", "reboot")
        except NotOffered:
            self.call("GET", "/axis-cgi/restart.cgi")
