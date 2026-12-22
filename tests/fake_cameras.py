"""Stand-ins for the makers' cameras, for tests and for trying the app by hand.

Each answers ``handle(method, path, query, headers, body)`` the way the maker's
documents say a camera does: it checks digests, holds to the maker's password
rules, keeps what it is told, and counts refused logins. ``serve`` puts one on a
real port; ``client`` gives an httpx client that talks to it without a network.

    python tests/fake_cameras.py hikvision 80
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

LOCK_AFTER = 5


def _md5(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()


class Fake:
    maker = ""
    realm = "camera"
    users: dict = {}

    def __init__(self) -> None:
        self.users = dict(type(self).users)      # name -> [password, level]
        self.refused = 0
        self.locked = False
        self.calls: list = []
        self.set: dict = {}
        self.nonce = "0123456789abcdef"

    # -- digest logins
    def who(self, method: str, target: str, headers: dict) -> str:
        """The signed-in account, or "". A wrong login is counted."""
        given = headers.get("authorization", "")
        if not given:
            return ""
        f = {k: v.strip('"') for k, v in re.findall(r'(\w+)=("[^"]*"|[^,\s]+)', given)}
        name = f.get("username", "")
        if self.locked:
            return ""
        if name in self.users:
            ha1 = _md5(f"{name}:{self.realm}:{self.users[name][0]}")
            ha2 = _md5(f"{method}:{target}")
            want = _md5(f"{ha1}:{f.get('nonce')}:{f.get('nc')}:{f.get('cnonce')}:auth:{ha2}")
            if f.get("response") == want and f.get("uri") == target:
                return name
        self.count()
        return ""

    def count(self) -> None:
        self.refused += 1
        self.locked = self.refused >= LOCK_AFTER

    def challenge(self, body: str = "") -> tuple:
        return 401, {"WWW-Authenticate":
                     f'Digest realm="{self.realm}", qop="auth", nonce="{self.nonce}"'}, body

    def handle(self, method, path, query, headers, body) -> tuple:
        raise NotImplementedError

    def answer(self, method: str, target: str, headers: dict, body: bytes) -> tuple:
        parts = urlsplit(target)
        self.calls.append(f"{method} {parts.path}")
        status, out_headers, out = self.handle(
            method, parts.path, dict(parse_qsl(parts.query, keep_blank_values=True)),
            {"target": target, **{k.lower(): v for k, v in headers.items()}}, body)
        return status, out_headers, out if isinstance(out, bytes) else out.encode()


# --- Hikvision -----------------------------------------------------------------

class Hikvision(Fake):
    """New until activated; 8 to 16 characters; XML with its own namespace."""
    maker = "Hikvision"

    def __init__(self, active: bool = False, password: str = "") -> None:
        super().__init__()
        self.active = active
        if active:
            self.users = {"admin": [password, "Administrator"]}
        self.on = {"EZVIZ": True, "UPnP": True, "ssh": False}
        self.name = "IP CAMERA"
        self.secret = ""

    def status(self, code: int, sub: str, http: int = 200) -> tuple:
        return http, {}, (f'<ResponseStatus xmlns="http://www.hikvision.com/ver20/XMLSchema">'
                          f"<statusCode>{code}</statusCode><subStatusCode>{sub}</subStatusCode>"
                          "</ResponseStatus>")

    def tag(self, body: bytes, name: str) -> str:
        m = re.search(rf"<{name}>(.*?)</{name}>".encode(), body, re.S)
        return m.group(1).decode() if m else ""

    def handle(self, method, path, query, headers, body):
        if path == "/SDK/activateStatus":
            return 200, {}, ('<ActivateStatus xmlns="http://www.hikvision.com/ver20/XMLSchema">'
                             f"<Activated>{str(self.active).lower()}</Activated></ActivateStatus>")
        if path == "/ISAPI/Security/challenge" and not self.active:
            from cryptography.hazmat.primitives.asymmetric import padding, rsa
            modulus = int(base64.b64decode(self.tag(body, "key")), 16)
            self.secret = binascii.hexlify(hashlib.md5(b"random").digest()).decode()
            sealed = rsa.RSAPublicNumbers(65537, modulus).public_key().encrypt(
                self.secret.encode(), padding.PKCS1v15())
            return 200, {}, f"<Challenge><key>{base64.b64encode(sealed.hex().encode()).decode()}" \
                            "</key></Challenge>"
        if path == "/ISAPI/System/activate":
            if self.active:
                return self.status(4, "hasActivated", 403)
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            raw = binascii.unhexlify(base64.b64decode(self.tag(body, "password")))
            dec = Cipher(algorithms.AES(bytes.fromhex(self.secret)), modes.ECB()).decryptor()
            plain = (dec.update(raw) + dec.finalize()).rstrip(b"\0").decode()
            assert plain[:16] == self.secret[:16]
            if len(plain[16:]) < 8:
                return self.status(6, "riskPassword", 400)
            self.active, self.users = True, {"admin": [plain[16:], "Administrator"]}
            return self.status(1, "ok")
        if not self.active:
            return self.status(4, "notActivated", 403)
        name = self.who(method, headers["target"], headers)
        if not name:
            return self.challenge("<userCheck><lockStatus>lock</lockStatus></userCheck>"
                                  if self.locked else "")
        if path == "/ISAPI/System/deviceInfo":
            if method == "PUT":
                self.name = self.tag(body, "deviceName")
                return self.status(1, "ok")
            return 200, {}, ('<?xml version="1.0" encoding="UTF-8"?>\n<DeviceInfo>'
                             f"<deviceName>{self.name}</deviceName><model>DS-2CD2083G2</model>"
                             "<serialNumber>DS-2CD2083G2-TEST0001</serialNumber>"
                             "<macAddress>c0:56:e3:00:00:01</macAddress>"
                             "<firmwareVersion>V5.7.19</firmwareVersion>"
                             "<firmwareReleasedDate>build 240101</firmwareReleasedDate>"
                             "<manufacturer>hikvision</manufacturer></DeviceInfo>")
        if path.startswith("/ISAPI/Security/users"):
            if method == "GET":
                rows = "".join(f"<User><id>{i}</id><userName>{n}</userName><userLevel>{u[1]}"
                               "</userLevel></User>" for i, (n, u) in enumerate(self.users.items(), 1))
                return 200, {}, f"<UserList>{rows}</UserList>"
            if self.tag(body, "loginPassword") != self.users[name][0]:
                return self.status(6, "badXmlContent", 400)
            if not 8 <= len(self.tag(body, "password")) <= 16:
                return self.status(6, "userPwdLenUnder8", 400)
            self.users[self.tag(body, "userName")] = [self.tag(body, "password"),
                                                      self.tag(body, "userLevel")]
            return self.status(1, "ok")
        if m := re.fullmatch(r"/ISAPI/System/Network/(EZVIZ|UPnP|ssh|telnetd)", path):
            if m.group(1) not in self.on:
                return self.status(4, "notSupport", 403)
            if method == "PUT":
                self.on[m.group(1)] = self.tag(body, "enabled") == "true"
                return self.status(1, "ok")
            return 200, {}, f"<X><enabled>{str(self.on[m.group(1)]).lower()}</enabled></X>"
        if path == "/ISAPI/System/Network/interfaces/1/ipAddress":
            self.set["address"] = {k: self.tag(body, k) for k in
                                   ("addressingType", "ipAddress", "subnetMask")}
            return self.status(7, "rebootRequired")
        if path == "/ISAPI/System/reboot":
            self.set["restarted"] = True
            return self.status(1, "ok")
        if path == "/ISAPI/System/time":
            self.set["time"] = {k: self.tag(body, k) for k in ("timeMode", "timeZone", "localTime")}
            return self.status(1, "ok")
        if path == "/ISAPI/System/time/ntpServers/1":
            self.set["ntp"] = self.tag(body, "hostName") or self.tag(body, "ipAddress")
            return self.status(1, "ok")
        return self.status(4, "notSupport", 404)


# --- Dahua ---------------------------------------------------------------------

class Dahua(Fake):
    """Answers OK to an NTP address it does not keep, as newer firmware does."""
    maker = "Dahua"

    def __init__(self, init: int = 2, password: str = "admin") -> None:
        super().__init__()
        self.init = init
        self.users = {"admin": [password, "admin"]} if init != 1 else {}
        self.config = {"RTSP.Enable": "false", "UPnP.Enable": "true", "T2UServer.Enable": "true",
                       "Telnet.Enable": "true", "NTP.Address": "clock.isc.org",
                       "Network.DefaultInterface": "eth0",
                       "Network.eth0.PhysicalAddress": "9C:14:63:00:00:01"}
        self.key = None

    def outside(self, body: bytes) -> tuple:
        from cryptography.hazmat.primitives.asymmetric import padding, rsa
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        call = json.loads(body)
        self.key = self.key or rsa.generate_private_key(65537, 2048)
        params: dict = {}
        if call["method"] == "DevInit.getStatus":
            params = {"Find": "AB", "Init": self.init, "Status": 0}
        elif call["method"] == "Security.getEncryptInfo":
            params = {"pub": f"N:{self.key.public_key().public_numbers().n:X},E:010001"}
        elif call["method"] == "DevInit.account":
            sealed = call["params"]
            once = self.key.decrypt(bytes.fromhex(sealed["salt"]), padding.PKCS1v15())
            dec = Cipher(algorithms.AES(once), modes.CBC(b"0" * 16)).decryptor()
            plain = dec.update(base64.b64decode(sealed["content"])) + dec.finalize()
            account = json.loads(plain.rstrip(b"\0"))
            self.users = {account["name"]: [account["pwd"], "admin"]}
            self.init = 2
        return 200, {}, json.dumps({"id": call["id"], "params": params, "result": True})

    def handle(self, method, path, query, headers, body):
        if path == "/OutsideCmd":
            return self.outside(body)
        name = self.who(method, headers["target"], headers)
        if not name:
            return self.challenge()
        action = query.get("action")
        if path == "/cgi-bin/magicBox.cgi":
            known = {"getDeviceType": "type=IPC-HDW2831T", "getSerialNo": "sn=TEST0002",
                     "getSoftwareVersion": "version=2.800.0,build:2023-01-01",
                     "getVendor": "vendor=Dahua"}
            if action == "reboot":
                self.set["restarted"] = True
                return 200, {}, "OK\r\n"
            return 200, {}, known.get(action, "Error")
        if path == "/cgi-bin/userManager.cgi":
            if action == "getUserInfoAll":
                return 200, {}, "".join(
                    f"users[{i}].Name={n}\r\nusers[{i}].Group={u[1]}\r\n"
                    for i, (n, u) in enumerate(self.users.items()))
            if action == "modifyPassword":
                if self.users.get(query["name"], [None])[0] != query["pwdOld"]:
                    return 400, {}, "Error\r\nBad Request!"
                self.users[query["name"]][0] = query["pwd"]
            elif action == "addUser":
                self.users[query["user.Name"]] = [query["user.Password"], query["user.Group"]]
            elif action == "deleteUser":
                self.users.pop(query["name"], None)
            return 200, {}, "OK\r\n"
        if path == "/cgi-bin/configManager.cgi":
            if action == "getConfig":
                rows = [f"table.{k}={v}" for k, v in self.config.items()
                        if k.split(".")[0] == query["name"]]
                return (200, {}, "\r\n".join(rows)) if rows else (200, {}, "Error\r\n")
            for key, value in query.items():
                if key not in ("action", "NTP.Address"):
                    self.config[key] = value
            return 200, {}, "OK\r\n"
        if path == "/cgi-bin/global.cgi":
            self.set["time"] = query["time"]
            return 200, {}, "OK\r\n"
        return 404, {}, ""


# --- Axis ----------------------------------------------------------------------

class Axis(Fake):
    """No account at all until the first is made; 15 characters from AXIS OS 13."""
    maker = "Axis"
    realm = "AXIS_ACCC8E000003"

    def __init__(self, password: str = "", policy: str = "length") -> None:
        super().__init__()
        self.policy = policy
        self.users = {"root": [password, "admin"]} if password else {}

    def handle(self, method, path, query, headers, body):
        if path == "/axis-cgi/systemready.cgi":
            return 200, {}, json.dumps({"apiVersion": "1.4", "method": "systemready", "data": {
                "systemready": "yes", "needsetup": "no" if self.users else "yes",
                "passphrasepolicy": self.policy}})
        props = {"Brand": "AXIS", "ProdShortName": "AXIS P3265-LV", "SerialNumber": "ACCC8E000003",
                 "Version": "13.0.1"}
        if path == "/axis-cgi/basicdeviceinfo.cgi" and b"Unrestricted" in body:
            return 200, {}, json.dumps({"data": {"propertyList": props}})
        form = dict(parse_qsl(body.decode("utf-8", "replace")))
        if path == "/axis-cgi/pwdgrp.cgi" and not self.users:
            if form.get("user") != "root" or form.get("action") != "add":
                return 401, {}, "Error: initial admin user must be created first."
            if len(form["pwd"]) < 15:
                return 200, {}, "Error:  invalid password."
            self.users["root"] = [form["pwd"], "admin"]
            return 200, {}, "Created account root."
        name = self.who(method, headers["target"], headers)
        if not name:
            return self.challenge()
        if path == "/axis-cgi/basicdeviceinfo.cgi":
            return 200, {}, json.dumps({"data": {"propertyList": props}})
        if path == "/axis-cgi/pwdgrp.cgi":
            if query.get("action") == "get":
                every = ",".join(self.users)
                admins = ",".join(n for n, u in self.users.items() if u[1] == "admin")
                return 200, {}, f'admin="{admins}"\noperator="{admins}"\nviewer="{every}"\n'
            if len(form.get("pwd", "x" * 15)) < 15:
                return 200, {}, "Error:  invalid password."
            level = "admin" if "admin" in form.get("sgrp", "") else "viewer"
            old = self.users.get(form["user"], ["", level])
            self.users[form["user"]] = [form["pwd"], old[1]]
            return 200, {}, f"Modified account {form['user']}."
        if path == "/vapix/services":
            self.set["onvif"] = True
            return 200, {}, "<ok/>"
        if path.startswith("/axis-cgi/") and method == "POST":
            call = json.loads(body)
            self.set[call["method"]] = call.get("params")
            data = {"devices": [{"name": "eth0"}]} if call["method"] == "getNetworkInfo" else {}
            return 200, {}, json.dumps({"method": call["method"], "data": data})
        return 404, {}, ""


# --- Reolink -------------------------------------------------------------------

class Reolink(Fake):
    """Its own logins and sessions. The clock counts seconds west of UTC, and is
    off by the difference the first time zone and time are set together."""
    maker = "Reolink"

    def __init__(self, password: str = "") -> None:
        super().__init__()
        self.users = {"admin": [password, "admin"]}
        self.token = ""
        self.ports = {"httpEnable": 1, "httpPort": 80, "rtspEnable": 0, "rtspPort": 554,
                      "onvifEnable": 0, "onvifPort": 8000}
        self.p2p, self.upnp = 1, 1
        self.clock = {"timeZone": 0, "year": 2020, "mon": 1, "day": 1, "hour": 0, "min": 0,
                      "sec": 0, "timeFmt": "DD/MM/YYYY", "hourFmt": 0}
        self.dst: dict = {"enable": 0}
        self.zone_set = False

    def handle(self, method, path, query, headers, body):
        if path != "/cgi-bin/api.cgi" or method != "POST":
            return 404, {}, ""
        call = json.loads(body)[0]
        cmd, param = call["cmd"], call.get("param") or {}

        def ok(value=None):
            return 200, {}, json.dumps([{"cmd": cmd, "code": 0, "value": value or {"rspCode": 200}}])

        def no(code, detail):
            return 200, {}, json.dumps([{"cmd": cmd, "code": 1,
                                         "error": {"rspCode": code, "detail": detail}}])
        if cmd == "Login":
            user = param["User"]
            if self.locked:
                return no(-506, "Login has been locked, please try again later!")
            if self.users.get(user["userName"], [None])[0] != user["password"]:
                self.count()
                return no(-7, "login failed")
            self.token = f"token{len(self.calls)}"
            return ok({"Token": {"leaseTime": 3600, "name": self.token}})
        if not self.token or query.get("token") != self.token:
            return no(-6, "please login first")
        if cmd == "GetDevInfo":
            return ok({"DevInfo": {"model": "RLC-810A", "serial": "0000", "firmVer": "v3.1.0"}})
        if cmd == "GetLocalLink":
            return ok({"LocalLink": {"mac": "ec:71:db:00:00:04", "type": "DHCP", "static": {},
                                     "dns": {"auto": 1}}})
        if cmd == "SetLocalLink":
            self.set["address"] = param["LocalLink"]
        elif cmd == "GetUser":
            return ok({"User": [{"userName": n, "level": u[1]} for n, u in self.users.items()]})
        elif cmd == "ModifyUser":
            user = param["User"]
            if self.users[user["userName"]][0] != user["oldPassword"]:
                return no(-502, "password  wrong")
            self.users[user["userName"]][0] = user["newPassword"]
            self.token = ""
        elif cmd == "AddUser":
            self.users[param["User"]["userName"]] = [param["User"]["password"],
                                                     param["User"]["level"]]
        elif cmd == "DelUser":
            self.users.pop(param["User"]["userName"], None)
        elif cmd == "GetNetPort":
            return ok({"NetPort": dict(self.ports)})
        elif cmd == "SetNetPort":
            self.ports, self.token = param["NetPort"], ""
        elif cmd in ("GetP2p", "GetUpnp"):
            key = cmd[3:]
            return ok({key: {"enable": self.p2p if key == "P2p" else self.upnp}})
        elif cmd == "SetP2p":
            self.p2p = param["P2p"]["enable"]
        elif cmd == "SetUpnp":
            self.upnp = param["Upnp"]["enable"]
        elif cmd == "GetTime":
            return ok({"Time": dict(self.clock), "Dst": dict(self.dst)})
        elif cmd == "SetTime":
            new, moved = param["Time"], param["Time"]["timeZone"] != self.clock["timeZone"]
            if moved:
                at = datetime(new["year"], new["mon"], new["day"], new["hour"], new["min"])
                at -= timedelta(seconds=new["timeZone"])
                new = {**new, "year": at.year, "mon": at.month, "day": at.day, "hour": at.hour}
            self.clock, self.dst = new, param.get("Dst") or self.dst
        elif cmd == "SetNtp":
            self.set["ntp"] = param["Ntp"]
        elif cmd == "SetDevName":
            self.set["name"] = param["DevName"]["name"]
        elif cmd == "Reboot":
            self.set["restarted"] = True
        elif cmd == "Logout":
            self.token = ""
        else:
            return no(-9, "not support")
        return ok()


# --- anything with ONVIF ---------------------------------------------------------

class Onvif(Fake):
    """A camera of a small brand: ONVIF only, and a clock four years behind."""
    maker = "Uniview"

    def __init__(self, password: str = "123456") -> None:
        super().__init__()
        self.users = {"admin": [password, "Administrator"]}
        self.behind = timedelta(days=1460)

    def now(self) -> datetime:
        return datetime.now(timezone.utc) - self.behind

    def handle(self, method, path, query, headers, body):
        if path != "/onvif/device_service":
            return 404, {}, ""
        text = body.decode()
        call = re.search(r"<s:Body><(?:tds|trt):(\w+)", text).group(1)
        self.set["last"] = text

        def reply(inner="", status=200):
            return status, {}, (
                '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
                'xmlns:tds="http://www.onvif.org/ver10/device/wsdl" '
                f'xmlns:tt="http://www.onvif.org/ver10/schema"><s:Body>{inner}</s:Body>'
                "</s:Envelope>")

        def tag(name):
            m = re.search(rf"<t[dt]s?:{name}>(.*?)</t[dt]s?:{name}>", text, re.S)
            return m.group(1) if m else ""

        def fault(code):
            return reply(f"<s:Fault><s:Code><s:Subcode><s:Value>ter:{code}</s:Value></s:Subcode>"
                         f"</s:Code><s:Reason><s:Text>{code}</s:Text></s:Reason></s:Fault>", 400)
        if call == "GetSystemDateAndTime":
            n = self.now()
            return reply("<tds:SystemDateAndTime><tt:UTCDateTime><tt:Time>"
                         f"<tt:Hour>{n.hour}</tt:Hour><tt:Minute>{n.minute}</tt:Minute>"
                         f"<tt:Second>{n.second}</tt:Second></tt:Time><tt:Date><tt:Year>{n.year}"
                         f"</tt:Year><tt:Month>{n.month}</tt:Month><tt:Day>{n.day}</tt:Day></tt:Date>"
                         "</tt:UTCDateTime></tds:SystemDateAndTime>")
        m = re.search(r"<Username>(.*?)</Username><Password[^>]*>(.*?)</Password>.*?"
                      r"<Nonce[^>]*>(.*?)</Nonce>.*?<Created[^>]*>(.*?)</Created>", text, re.S)
        if not m:
            return fault("NotAuthorized")
        name, digest, nonce, created = m.groups()
        when = datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        want = base64.b64encode(hashlib.sha1(
            base64.b64decode(nonce) + created.encode()
            + self.users.get(name, ["\0"])[0].encode()).digest()).decode()
        if self.locked or digest != want or abs((when - self.now()).total_seconds()) > 30:
            self.count()
            return fault("NotAuthorized")
        if call == "GetDeviceInformation":
            return reply("<tds:Manufacturer>UNIVIEW</tds:Manufacturer><tds:Model>IPC2124</tds:Model>"
                         "<tds:FirmwareVersion>B1</tds:FirmwareVersion>"
                         "<tds:SerialNumber>TEST0005</tds:SerialNumber>")
        if call == "GetNetworkInterfaces":
            return reply('<tds:NetworkInterfaces token="eth0"><tt:Enabled>true</tt:Enabled>'
                         "<tt:Info><tt:HwAddress>48:EA:63:00:00:05</tt:HwAddress></tt:Info>"
                         "<tt:IPv4><tt:Enabled>true</tt:Enabled><tt:Config><tt:FromDHCP>"
                         "<tt:Address>192.168.1.13</tt:Address><tt:PrefixLength>24</tt:PrefixLength>"
                         "</tt:FromDHCP><tt:DHCP>true</tt:DHCP></tt:Config></tt:IPv4>"
                         "</tds:NetworkInterfaces>")
        if call == "GetUsers":
            return reply("".join(f"<tds:User><tt:Username>{n}</tt:Username><tt:UserLevel>{u[1]}"
                                 "</tt:UserLevel></tds:User>" for n, u in self.users.items()))
        if call in ("SetUser", "CreateUsers"):
            who, pw = tag("Username"), tag("Password")
            if len(pw) < 9:
                return fault("PasswordTooWeak")
            if (who in self.users) == (call == "CreateUsers"):
                return fault("UsernameClash" if call == "CreateUsers" else "UsernameMissing")
            self.users[who] = [pw, tag("UserLevel")]
            return reply()
        if call == "SetSystemDateAndTime":
            self.set["clock"] = tag("DateTimeType"), tag("TZ")
            self.behind = timedelta(0)
            return reply()
        if call == "SetNetworkInterfaces":
            self.set["address"] = tag("Address"), tag("PrefixLength"), tag("DHCP")
            return reply("<tds:RebootNeeded>true</tds:RebootNeeded>")
        if call in ("SetNTP", "SetHostname", "SetDNS", "SetNetworkDefaultGateway", "SystemReboot"):
            self.set[call] = tag("DNSname") or tag("IPv4Address") or tag("Name") or True
            return reply()
        return fault("ActionNotSupported")


KINDS = {"hikvision": Hikvision, "dahua": Dahua, "axis": Axis, "reolink": Reolink, "onvif": Onvif}


def client(fake: Fake):
    """An httpx client whose every request goes to ``fake``."""
    import httpx

    def go(request: "httpx.Request") -> "httpx.Response":
        status, headers, body = fake.answer(request.method, request.url.raw_path.decode(),
                                            dict(request.headers), request.content)
        return httpx.Response(status, headers=headers, content=body)
    return httpx.Client(transport=httpx.MockTransport(go))


def serve(fake: Fake, port: int, host: str = "") -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _go(self):
            size = int(self.headers.get("Content-Length") or 0)
            status, headers, body = fake.answer(self.command, self.path, dict(self.headers),
                                                self.rfile.read(size))
            self.send_response(status)
            for key, value in {"Content-Length": str(len(body)), **headers}.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)
        do_GET = do_POST = do_PUT = do_DELETE = _go

        def log_message(self, *_args):
            pass
    return ThreadingHTTPServer((host, port), Handler)


def move_when_told(camera: Fake) -> None:
    """Really change this machine's address when the camera is told to. Only for
    a camera with a network namespace of its own."""
    import subprocess
    at = ""
    while True:
        time.sleep(0.5)
        told = str(camera.set.get("address", "")) + str(
            getattr(camera, "config", {}).get("Network.eth0.IPAddress", ""))
        found = re.search(r"\d+\.\d+\.\d+\.\d+", told)
        if found and found.group() != at:
            at = found.group()
            time.sleep(1)
            subprocess.run(["ip", "addr", "flush", "dev", "eth0"], check=False)
            subprocess.run(["ip", "addr", "add", f"{at}/24", "dev", "eth0"], check=False)


if __name__ == "__main__":
    # "hikvision 80" or "dahua 80 1" (the last value goes to the camera).
    kind = KINDS[sys.argv[1]]
    camera = kind(*[int(a) if a.isdigit() and kind is Dahua else a for a in sys.argv[3:]])
    server = serve(camera, int(sys.argv[2]))
    if os.environ.get("FAKE_MOVES"):
        threading.Thread(target=move_when_told, args=(camera,), daemon=True).start()
    print(f"{camera.maker} on port {sys.argv[2]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        time.sleep(0)
