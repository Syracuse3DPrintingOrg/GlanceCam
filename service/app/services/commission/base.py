"""What every camera driver offers, and how it says no."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import httpx


class SetupError(Exception):
    """A step the camera did not carry out. The text is for the reader."""


class LoginRefused(SetupError):
    """The login was rejected: nothing else may be tried with it."""


class NoAnswer(SetupError):
    """The camera went quiet. Expected right after its address was changed."""


class NotOffered(SetupError):
    """This camera has no way to do that over this interface."""


@dataclass
class Address:
    """Where a camera should live: DHCP, or fixed with the network's details."""
    dhcp: bool = True
    ip: str = ""
    prefix: int = 24
    gateway: str = ""
    dns: str = ""


def mask(prefix: int) -> str:
    bits = (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF
    return ".".join(str(bits >> s & 255) for s in (24, 16, 8, 0))


def posix_tz(name: str, now: Optional[datetime] = None) -> str:
    """A zone name as the POSIX rule cameras take, from the zone's own file.

    ``America/New_York`` becomes ``EST5EDT,M3.2.0,M11.1.0``: the last line of a
    TZif file is that rule for all future dates. "" when it cannot be read.
    """
    try:
        import importlib.resources
        import zoneinfo
        for root in zoneinfo.TZPATH:
            try:
                with open(f"{root}/{ZoneInfo(name).key}", "rb") as fh:
                    data = fh.read()
                break
            except OSError:
                continue
        else:
            data = importlib.resources.files("tzdata").joinpath(
                "zoneinfo", *ZoneInfo(name).key.split("/")).read_bytes()
        rule = data.rstrip(b"\n").rsplit(b"\n", 1)[-1].decode("ascii")
    except Exception:  # noqa: BLE001 - an unknown zone or a system without zone files
        return ""
    return rule if re.match(r"^[A-Za-z<]", rule) else ""


def dst_rule(rule: str) -> dict:
    """The daylight saving dates in a POSIX zone rule, or {} without any. Pure.

    ``{"start": (month, week, weekday, hour), "end": ...}``; week 5 is the last
    one, weekday 0 is Sunday, and the hour is local time at that moment.
    """
    found = re.findall(r",M(\d+)\.(\d)\.(\d)(?:/(-?\d+))?", rule or "")
    if len(found) != 2:
        return {}
    return {key: (int(m), int(w), int(d), min(23, max(0, int(h or 2))))
            for key, (m, w, d, h) in zip(("start", "end"), found)}


def utc_offset_minutes(name: str, now: Optional[datetime] = None) -> int:
    """The zone's standard offset (no daylight saving) in minutes, or 0."""
    try:
        zone = ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return 0
    year = (now or datetime.now(timezone.utc)).year
    offsets = [datetime(year, month, 1, tzinfo=zone) for month in (1, 7)]
    return min(int((d.utcoffset() - (d.dst() or d.utcoffset() * 0)).total_seconds() // 60)
               for d in offsets)


class Driver:
    """One signed-in camera. A method a camera cannot do raises NotOffered."""

    name = ""

    def __init__(self, host: str, username: str, password: str, *,
                 ports: Optional[list] = None, self_signed: bool = False,
                 client: Optional[httpx.Client] = None):
        self.host, self.username, self.password = host, username, password
        self.ports = ports or []
        self._auth: Optional[httpx.Auth] = None
        self.client = client or httpx.Client(
            timeout=8.0, follow_redirects=False, trust_env=False, verify=not self_signed)
        # A new password is worth encrypting even under a certificate nobody
        # vouches for, when the person allowed that; otherwise only a camera with
        # no plain web port is asked over TLS.
        secure = 443 in self.ports and (self_signed or not {80, 8000, 8080} & set(self.ports))
        self.base = f"https://{host}" if secure else f"http://{host}"

    def close(self) -> None:
        self.client.close()

    def info(self) -> dict:
        """``{maker, model, serial, firmware, mac}``; the login is proven by it."""
        raise NotOffered("")

    def accounts(self) -> list:
        """``[{name, level}]`` of every account on the camera."""
        raise NotOffered("This camera does not list its accounts.")

    def set_password(self, new: str) -> None:
        """Give the account that is signed in a new password, and use it."""
        raise NotOffered("This camera's password can only be changed on its own page.")

    def add_viewer(self, username: str, password: str) -> None:
        """An account that may watch and nothing else; updated when it exists."""
        raise NotOffered("This camera does not take new accounts this way.")

    def set_clock(self, ntp: str, zone: str) -> str:
        """Time from ``ntp`` ("" for the time now) in ``zone``. Returns a note."""
        raise NotOffered("This camera's clock cannot be set this way.")

    def enable_streams(self) -> str:
        """Turn on RTSP and ONVIF where they ship switched off."""
        raise NotOffered("")

    def close_services(self) -> str:
        """Turn off what a camera on a guarded network has no use for: cloud
        links, UPnP port forwarding, Telnet and SSH. Returns what was closed."""
        raise NotOffered("This camera has no switches for cloud access or UPnP here.")

    def set_name(self, name: str) -> None:
        raise NotOffered("This camera does not take a name this way.")

    def set_address(self, address: Address) -> str:
        """Move the camera. Last of all steps: the login ends here."""
        raise NotOffered("This camera's address cannot be set this way.")

    def restart(self) -> None:
        raise NotOffered("This camera cannot be restarted this way.")

    # -- shared by the HTTP drivers
    def call(self, method: str, path: str, **kw) -> httpx.Response:
        """One request with the login. Raises SetupError in words."""
        try:
            resp = self.client.request(method, self.base + path, auth=self.auth(), **kw)
        except httpx.HTTPError as exc:
            if "CERTIFICATE_VERIFY_FAILED" in str(exc):
                raise SetupError("The camera's certificate is self-signed. Allow "
                                 "self-signed certificates to go on.") from None
            raise NoAnswer(f"The camera did not answer ({exc.__class__.__name__}).") from None
        except (httpx.InvalidURL, OSError) as exc:
            raise NoAnswer(f"The camera did not answer ({exc.__class__.__name__}).") from None
        if resp.status_code == 401:
            raise LoginRefused("The camera did not accept that username or password.")
        return resp

    def auth(self) -> Optional[httpx.Auth]:
        if not self.username:
            return None
        # Kept between calls: a digest is then sent along at once, and one
        # connection's worth of calls is one login to the camera.
        if self._auth is None:
            self._auth = DigestOrBasic(self.username, self.password)
        return self._auth

    def signed_in_as(self, password: str) -> None:
        self.password, self._auth = password, None


class DigestOrBasic(httpx.DigestAuth):
    """Answers the challenge the camera sends, once. Digest is taken when both
    kinds are offered, since Basic hands the password over as it is."""

    def __init__(self, username: str, password: str):
        super().__init__(username, password)
        self._plain = httpx.BasicAuth(username, password)

    def auth_flow(self, request):
        flow = super().auth_flow(request)
        response = yield next(flow)
        offers = [o.lower() for o in response.headers.get_list("www-authenticate")]
        if (response.status_code == 401 and any(o.startswith("basic") for o in offers)
                and not any(o.startswith("digest") for o in offers)):
            yield next(self._plain.auth_flow(request))
            return
        try:
            yield flow.send(response)
        except StopIteration:
            pass
