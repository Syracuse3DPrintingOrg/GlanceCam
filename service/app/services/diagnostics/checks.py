"""The questions a diagnosis asks, in the order a technician would.

Each answer is a line: what was looked at, how it stands (``ok``, ``warn``,
``fail`` or ``info``), what was found, and what to do about it. The login is
tried once. Factory logins are tried only when asked for, inside the limit that
``commission.factory`` keeps.
"""
from __future__ import annotations

import socket
import ssl
from datetime import datetime, timezone
from typing import Callable, Optional
from urllib.parse import urlsplit

from .. import cameraport
from ..commission import assess, factory, signin
from ..commission.base import LoginRefused, NotOffered, SetupError
from ..discovery import identify, lanscan, onvif, rtsp
from . import reach, stream

OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"

# Doors a camera should not leave open, and what each is.
_RISKY = {23: "Telnet", 2323: "Telnet", 9527: "a debug console", 21: "FTP", 22: "SSH"}
_CLOCK_LIMIT = 60          # seconds a clock may be off before logins suffer
_MAX_STREAMS = 4


def _line(key: str, label: str, status: str, found: str, advice: str = "") -> dict:
    return {"key": key, "label": label, "status": status, "found": found, "advice": advice}


# --- judging what was measured (pure) ----------------------------------------

def judge_path(small: dict, large: Optional[dict] = None) -> dict:
    """The line for reachability, from two rounds of pings."""
    lost, sent = small["lost"], small["sent"]
    if lost == sent:
        return _line("path", "Network path", FAIL, "No answer to any packet.",
                     "Check power, the cable and the address.")
    found = f"{sent - lost} of {sent} packets answered, median {small['median_ms']} ms, " \
            f"{small['worst_ms']} ms at worst."
    if large and large["lost"] > max(1, lost):
        return _line("path", "Network path", FAIL,
                     f"{found} Of large packets, {large['lost']} of {large['sent']} were lost.",
                     "Large packets lost and small ones not points to a bad cable or plug, or a "
                     "port set to a fixed speed.")
    if lost > sent * 0.02 + 0.5:
        return _line("path", "Network path", FAIL if lost > sent * 0.1 else WARN, found,
                     "Packets are being lost. Check the cable, the switch port, or the Wi-Fi "
                     "signal at the camera.")
    if small["median_ms"] > 50 or small["worst_ms"] > 300:
        return _line("path", "Network path", WARN, found,
                     "The path is slow or uneven, which is usual for weak Wi-Fi. Pictures may "
                     "stall.")
    return _line("path", "Network path", OK, found)


def judge_link(link: dict) -> Optional[dict]:
    """The line for the cable on the camera port."""
    if not link.get("cable") or not link.get("speed"):
        return None
    found = f"{link['speed']} Mb/s, {link.get('duplex') or 'unknown'} duplex."
    if link["speed"] < 100 or link.get("duplex") == "half":
        return _line("link", "Cable link", WARN, found,
                     "A camera should connect at 100 Mb/s full duplex or faster. Try another "
                     "cable, and look at the plugs for a bent or missing wire.")
    return _line("link", "Cable link", OK, found)


def judge_clock(offset: float) -> dict:
    off = abs(offset)
    if off <= 5:
        return _line("clock", "Clock", OK, "Right to within 5 seconds.")
    words = (f"{off:.0f} seconds" if off < 120 else f"{off / 60:.0f} minutes" if off < 7200
             else f"{off / 3600:.0f} hours" if off < 172800 else f"{off / 86400:.0f} days")
    found = f"{words} {'ahead' if offset > 0 else 'behind'}."
    return _line("clock", "Clock", WARN if off > _CLOCK_LIMIT else INFO, found,
                 "Give the camera a time server. A wrong clock puts the wrong time on "
                 "recordings and makes some programs' logins fail." if off > _CLOCK_LIMIT else "")


def judge_stream(name: str, got: dict) -> dict:
    """The line for one stream that was played."""
    key, label = f"stream-{name.lower().replace(' ', '-')}", name
    if got["status"] == rtsp.LOGIN:
        return _line(key, label, FAIL, "The camera refused the login for this stream.",
                     "Check that the account may watch live video.")
    if got["status"] != rtsp.OK:
        return _line(key, label, FAIL, rtsp.MESSAGES.get(got["status"], "No stream."),
                     "Run camera setup again to find its stream address.")
    if not got["packets"]:
        return _line(key, label, FAIL, "The camera accepted the request and sent no video.",
                     "Restart the camera. If it stays like this, too many viewers may be "
                     "connected to it.")
    size = "x".join(str(n) for n in got["resolution"] or [])
    parts = [p for p in (got["codec"], size, f"{got['fps']:g} fps" if got["fps"] else "",
                         f"{got['kbps'] / 1000:.1f} Mb/s" if got["kbps"] >= 1000
                         else f"{got['kbps']} kb/s",
                         f"a full picture every {got['keyframe_seconds']:g} s"
                         if got["keyframe_seconds"] else "",
                         "with sound" if got["audio"] else "") if p]
    found = ", ".join(parts) + "."
    total = got["packets"] + got["lost"]
    if got.get("cut"):
        return _line(key, label, FAIL, f"{found} The camera ended the stream by itself.",
                     "Restart the camera and check that its power supply is strong enough, "
                     "above all with infrared light on.")
    if got["lost"] > total * 0.001:
        return _line(key, label, FAIL if got["lost"] > total * 0.02 else WARN,
                     f"{found} {got['lost']} of {total} packets never arrived.",
                     "The camera cannot send as fast as it records. Lower the bitrate, or check "
                     "the cable or Wi-Fi.")
    if got["keyframe_seconds"] and got["keyframe_seconds"] > 5:
        return _line(key, label, WARN, found,
                     "Set the I-frame interval to one or two seconds in the camera. Until then "
                     "the picture takes that long to appear.")
    if got["first_picture"] and got["first_picture"] > 4:
        return _line(key, label, WARN, f"{found} The first picture took "
                     f"{got['first_picture']:g} s.",
                     "Shorten the I-frame interval in the camera.")
    if got["fps"] and got["fps"] < 5:
        return _line(key, label, WARN, found, "Raise the frame rate in the camera if movement "
                     "looks jerky. Some cameras lower it in the dark.")
    return _line(key, label, OK, found)


# --- asking ------------------------------------------------------------------

def _certificate(host: str) -> Optional[dict]:
    """The line for the web page's certificate, without judging a self-signed
    one harshly: cameras have no other kind."""
    try:
        context = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=3) as raw, \
                context.wrap_socket(raw, server_hostname=host):
            return _line("tls", "Certificate", OK, "Trusted.")
    except ssl.SSLCertVerificationError as exc:
        if "expired" in str(exc):
            return _line("tls", "Certificate", INFO, "Expired.",
                         "Browsers warn about it. Renew it on the camera's page if you use that.")
        return _line("tls", "Certificate", INFO, "Self-signed, as cameras come.")
    except (OSError, ValueError):
        return None


def _open_doors(host: str) -> list:
    found = []
    for port in _RISKY:
        try:
            with socket.create_connection((host, port), timeout=0.7):
                found.append(port)
        except OSError:
            pass
    return found


def _anonymous(xaddr: str) -> bool:
    """Whether ONVIF hands out its video profiles to someone with no login."""
    try:
        reply = onvif.probe_client().post(xaddr, content=onvif.build_get_profiles(),
                                          headers=onvif._HEADERS, timeout=3.0)
    except Exception:  # noqa: BLE001 - no answer is the good answer here
        return False
    return bool(onvif.parse_profiles(reply.text))


def run(host: str, username: str = "", password: str = "", streams: Optional[list] = None,
        saved: Optional[dict] = None, try_factory: bool = False, self_signed: bool = False,
        report: Optional[Callable] = None) -> dict:
    """``{address, maker, model, serial, firmware, mac, lines}`` for one camera.

    ``streams`` are ``[(name, url)]`` to play; without any, the ones the camera
    names are used. ``saved`` is the saved camera this should be. The caller has
    checked ``host`` with the SSRF guard. Holds no login.
    """
    lines: list = []
    out = {"address": cameraport.shown_address(host), "maker": "", "model": "", "serial": "",
           "firmware": "", "mac": "", "lines": lines,
           "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    total = 8

    def add(line: Optional[dict], step: int) -> None:
        if line:
            lines.append(line)
        if report:
            report(step, total, {**out, "lines": list(lines)})

    def done() -> dict:
        ranks = [line["status"] for line in lines]
        out["result"] = FAIL if FAIL in ranks else WARN if WARN in ranks else OK
        return out

    if cameraport.is_stand_in(host):
        session = cameraport.status().get("session") or {}
        add(judge_link(session.get("link") or {}), 0)

    # The path, before anything that depends on it.
    ip = _resolve(host)
    if not ip:
        add(_line("path", "Network path", FAIL, "That name is not known on this network.",
                  "Use the camera's address instead."), 1)
        return done()
    small = reach.ping(ip)
    ports = lanscan._open_ports(ip, 2.0)
    if small is None or (small["lost"] == small["sent"] and ports):
        small = reach.connect_times(ip, ports[0]) if ports else {"sent": 20, "lost": 20}
        large = None
    else:
        large = reach.ping(ip, count=20, size=1400) if small["lost"] < small["sent"] else None
    add(judge_path(small, large), 1)
    if not ports:
        if small["lost"] < small["sent"]:
            add(_line("ports", "Services", FAIL, "The device answers and offers none of the "
                      "services a camera has.",
                      "It may still be starting, or RTSP and ONVIF are off in its settings."), 2)
        return done()

    # What it is.
    found = assess.look(ip)
    mac = found["mac"]
    out.update(mac=mac, **{k: found[k] for k in ("maker", "model", "serial", "firmware")})
    if saved and saved.get("mac") and mac and saved["mac"] != mac:
        add(_line("identity", "Identity", FAIL,
                  f"Another device answers here: {mac}, not {saved['mac']}.",
                  "Two devices may have the same address, or the camera was swapped. Search the "
                  "network to see where the saved one is."), 2)
    names = {554: "RTSP", 8554: "RTSP", 80: "web page", 443: "secure web page"}
    offered = list(dict.fromkeys(names.get(p, f"port {p}") for p in ports))
    has_rtsp = any(p in ports for p in (554, 8554))
    add(_line("ports", "Services", OK if has_rtsp else WARN, f"Offers {', '.join(offered)}.",
              "" if has_rtsp else "RTSP is off, so there is no stream to view. Turn it on in the "
              "camera's settings."), 2)

    # Its clock, which every ONVIF login depends on.
    xaddr = assess.onvif_address(ip, ports)
    if xaddr:
        try:
            reply = onvif.probe_client().post(
                xaddr, content=onvif.build_device_call("GetSystemDateAndTime"),
                headers=onvif._HEADERS, timeout=3.0)
            clock = onvif.parse_device_time(reply.text)
        except Exception:  # noqa: BLE001
            clock = None
        if clock:
            add(judge_clock((clock - datetime.now(timezone.utc)).total_seconds()), 3)
    else:
        add(_line("onvif", "ONVIF", INFO, "Not offered.",
                  "Recorders of another maker may need it. It is often off until switched on."), 3)

    # Signing in, once.
    refused = False
    if found["state"] == assess.NEW:
        add(_line("password", "Password", FAIL, "This camera has no password yet: whoever finds "
                  "it first can take it over.", "Commission it."), 4)
    elif username:
        driver = None
        try:
            driver, info, _words = signin.sign_in(found, signin.GIVEN, username, password,
                                                  self_signed)
            out.update({k: v for k, v in info.items() if v and k != "mac"})
            accounts = _accounts(driver)
            add(_line("login", "Login", OK, "Accepted."), 4)
            if accounts:
                add(_line("accounts", "Accounts", INFO, f"{', '.join(accounts)}.",
                          "Remove any that are not needed."), 4)
        except LoginRefused as exc:
            refused = True
            add(_line("login", "Login", FAIL, str(exc),
                      "Enter the right login. It was tried once, so the camera is not locked."), 4)
        except NotOffered:
            pass  # judged by the stream instead
        except SetupError as exc:
            add(_line("login", "Login", WARN, str(exc)), 4)
        finally:
            if driver:
                driver.close()
    else:
        add(_line("login", "Login", INFO, "Not checked: no login was given."), 4)

    # The streams.
    play = list(streams or [])
    if not play and has_rtsp and not refused:
        got = identify.identify(ip, username, password, found["family"])
        if got["ok"]:
            for number, channel in enumerate(got["channels"], 1):
                tail = f" {number}" if len(got["channels"]) > 1 else ""
                play += [(f"{label}{tail}", channel[key]) for label, key in
                         (("Main stream", "main_url"), ("Sub stream", "sub_url"))
                         if channel.get(key)]
        elif not got.get("auth"):
            add(_line("streams", "Streams", WARN, got["error"]), 5)
        elif username:
            add(_line("streams", "Streams", FAIL, "The camera did not accept this login for its "
                      "streams.", "Some makers keep a separate login for ONVIF and RTSP."), 5)
    wide_open = False
    for number, (name, url) in enumerate(play[:_MAX_STREAMS]):
        if refused or urlsplit(url or "").scheme.lower() != "rtsp":
            continue
        got = stream.play(url, username, password)
        wide_open = wide_open or got["open"]
        add(judge_stream(name, got), 5 if number == 0 else 6)

    # Who else could get in.
    if wide_open:
        add(_line("open", "Video without a login", FAIL,
                  "Anyone on this network can watch: the stream asked for no login.",
                  "Turn on RTSP authentication in the camera."), 7)
    if xaddr and _anonymous(xaddr):
        add(_line("onvif-open", "ONVIF without a login", WARN,
                  "The camera tells anyone on this network where its streams are.",
                  "Turn on ONVIF authentication in the camera."), 7)
    doors = _open_doors(ip)
    if doors:
        what = ", ".join(f"{_RISKY[p]} (port {p})" for p in doors)
        add(_line("doors", "Open service ports", FAIL if 23 in doors or 2323 in doors else WARN,
                  f"{what[:1].upper() + what[1:]}.",
                  "Turn these off in the camera. Commissioning does it where the maker offers "
                  "a switch."), 7)
    else:
        add(_line("doors", "Open service ports", OK, "No Telnet, FTP or SSH."), 7)
    if try_factory and found["state"] != assess.NEW:
        add(_factory_line(found, self_signed), 7)
    if 443 in ports:
        add(_certificate(ip), 7)
    add(None, total)
    return done()


def _accounts(driver) -> list:
    try:
        return [f"{a['name']} ({a['level']})" if a["level"] else a["name"]
                for a in driver.accounts()][:20]
    except SetupError:
        return []


def _factory_line(found: dict, self_signed: bool) -> dict:
    label = "Factory login"
    try:
        driver, _info, words = signin.sign_in(found, signin.FACTORY, self_signed=self_signed)
        driver.close()
        return _line("factory", label, FAIL, words, "Change the password now. Factory logins are "
                     "published, and the first thing tried by anyone who gets in.")
    except LoginRefused:
        return _line("factory", label, OK, "Refused, as it should be.")
    except SetupError as exc:
        return _line("factory", label, INFO, str(exc))


def _resolve(host: str) -> str:
    try:
        return socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
    except (OSError, IndexError):
        return ""


def as_text(result: dict) -> str:
    """The report as plain text, for a message or a ticket."""
    words = {OK: "OK", WARN: "Check", FAIL: "Problem", INFO: "Note"}
    head = " ".join(x for x in (result["maker"], result["model"]) if x) or "Camera"
    rows = [f"{head} at {result['address']}", f"Checked {result['time']}"]
    for key, label in (("serial", "Serial number"), ("firmware", "Firmware"),
                       ("mac", "MAC address")):
        if result.get(key):
            rows.append(f"{label}: {result[key]}")
    rows.append("")
    for line in result["lines"]:
        rows.append(f"[{words[line['status']]}] {line['label']}: {line['found']}")
        if line["advice"] and line["status"] in (WARN, FAIL):
            rows.append(f"    {line['advice']}")
    return "\n".join(rows) + "\n"
