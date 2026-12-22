"""Commission one camera with a profile, a step at a time.

The order matters. The clock comes first, because logins carry the time. The
password is changed as early as possible. The address is changed last, because
the camera is somewhere else afterwards. A step that fails is reported and the
rest go on, except where going on could lock somebody out.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from .. import cameraport, cameras, credentials, servicelog
from ..discovery import identify, neighbors, rtsp
from . import assess, profiles, signin
from .base import Address, Driver, LoginRefused, NotOffered, SetupError

DONE, FAILED, SKIPPED, RUNNING = "done", "failed", "skipped", "running"
COMPLETE, INCOMPLETE = "Complete", "Incomplete"
MOVE_WAIT = 90  # seconds a camera gets to come back at its new address


class Run:
    """One camera's commissioning. ``steps`` grows as it goes."""

    def __init__(self, target: dict, login: dict, profile: dict,
                 changed: Optional[Callable[[], None]] = None):
        self.host = target["host"]
        self.name = str(target.get("name") or "").strip()[:120]
        self.new_ip = str(target.get("address") or "")
        self.hint = str(target.get("maker") or "")[:60]
        self.login, self.profile = login, profile
        self.steps: list = []
        self.result = ""
        self.camera_id = ""
        self.info: dict = {}
        self.found: dict = {}
        self.port = cameraport.is_stand_in(self.host)
        self.before = cameraport.shown_address(self.host)
        self._changed = changed or (lambda: None)

    def view(self) -> dict:
        """What the page shows. Holds no login."""
        return {"host": self.host, "address": self.before, "name": self.name,
                "result": self.result, "steps": [dict(s) for s in self.steps],
                "maker": self.info.get("maker") or self.found.get("maker") or "",
                "model": self.info.get("model") or self.found.get("model") or "",
                "camera_id": self.camera_id}

    # -- steps
    def step(self, label: str, work: Callable[[], Optional[str]]) -> bool:
        """Run one step. True unless it failed. LoginRefused ends the run."""
        row = {"label": label, "status": RUNNING, "detail": ""}
        self.steps.append(row)
        self._changed()
        try:
            detail = work() or ""
            # A step may say it had nothing to do.
            row.update(status=SKIPPED if detail.startswith("-") else DONE,
                       detail=detail.lstrip("- "))
        except LoginRefused as exc:
            row.update(status=FAILED, detail=str(exc))
            self._changed()
            raise
        except NotOffered as exc:
            row.update(status=SKIPPED, detail=str(exc) or "This camera does not offer that.")
        except SetupError as exc:
            row.update(status=FAILED, detail=str(exc))
        except Exception as exc:  # noqa: BLE001 - an odd reply must not end a batch
            row.update(status=FAILED,
                       detail=f"The camera's answer could not be used ({exc.__class__.__name__}).")
        self._changed()
        return row["status"] != FAILED

    def failed(self, label: str) -> bool:
        return any(s["label"] == label and s["status"] == FAILED for s in self.steps)

    def go(self) -> dict:
        driver: Optional[Driver] = None
        try:
            driver = self._enter()
            if driver:
                self._set_up(driver)
        except LoginRefused:
            pass  # its step says why
        finally:
            if driver:
                driver.close()
        ok = driver is not None and not any(s["status"] == FAILED for s in self.steps)
        self.result = COMPLETE if ok else INCOMPLETE if driver else "Failed"
        self._record(driver)
        self._changed()
        return self.view()

    def _enter(self) -> Optional[Driver]:
        p = self.profile
        self.new_login = credentials.resolve(p["login_id"]) or ("", "")
        self.viewer = credentials.resolve(p["viewer_id"]) if p["viewer_id"] else None
        held: list = []

        def connect() -> str:
            self.found = assess.look(self.host, self.hint)
            if not self.found["ports"]:
                raise SetupError("Nothing answered at that address. Check that the camera is "
                                 "switched on and connected.")
            name = " ".join(x for x in (self.found["maker"], self.found["model"]) if x)
            return f"{name or 'A camera'} answered."
        if not self.step("Connect", connect):
            return None

        def first() -> str:
            driver, self.info = signin.first_password(
                self.found, self.new_login[1], p["self_signed"])
            held.append(driver)
            self.has_new_password = True
            return "The camera had no password. It has the profile's administrator password now."

        def enter() -> str:
            driver, self.info, words = signin.sign_in(
                self.found, self.login.get("how", signin.GIVEN), self.login.get("username", ""),
                self.login.get("password", ""), p["self_signed"])
            held.append(driver)
            return words
        self.has_new_password = False
        if self.found["state"] == assess.NEW:
            self.step("First password", first)
        else:
            self.step("Sign in", enter)
        if not held:
            # Not offered counts as skipped in a step, but nothing can follow it.
            self.steps[-1]["status"] = FAILED
            return None
        # The one seen on the cable is the one it will be recognised by: a camera
        # with Wi-Fi as well has two.
        self.info["mac"] = self.found["mac"] or neighbors.clean_mac(self.info.get("mac"))
        return held[0]

    def _set_up(self, driver: Driver) -> None:
        p = self.profile
        self.step("Clock", lambda: driver.set_clock(p["ntp"], p["zone"]))
        if p["streams"]:
            self.step("Video services", lambda: driver.enable_streams() or "- Already on.")
        self.step("Administrator password", lambda: self._password(driver))
        locked = not self.failed("Administrator password")
        if self.viewer and locked:
            self.step("Viewer account", lambda: self._viewer(driver))
        if p["close_services"]:
            self.step("Cloud and remote access", driver.close_services)
        if self.name:
            self.step("Name", lambda: driver.set_name(self.name) or f"{self.name}.")
        self.step("Other accounts", lambda: self._others(driver))
        proposal: list = []
        if p["live"] and locked:
            self.step("Streams", lambda: self._streams(driver, proposal))
        if p["addressing"] != "keep":
            if locked:
                self.step("Address", lambda: self._move(driver))
            else:
                self.step("Address", lambda: "- Left as it was, because the password was not "
                                             "changed.")
        if proposal:
            self.step("Live View", lambda: self._save(proposal))

    def _password(self, driver: Driver) -> str:
        new = self.new_login[1]
        if self.has_new_password or driver.password == new:
            return "- Already the profile's password."
        driver.set_password(new)
        try:
            driver.info()
        except LoginRefused:
            raise LoginRefused("The camera took the new password and then did not accept it. It "
                               "may need a moment: try signing in with the new password.") from None
        return f"Changed for {driver.username} and checked."

    def _viewer(self, driver: Driver) -> str:
        driver.add_viewer(*self.viewer)
        return f"{self.viewer[0]} can watch and change nothing."

    def _others(self, driver: Driver) -> str:
        known = {driver.username, self.viewer[0] if self.viewer else ""}
        extra = [f"{a['name']} ({a['level']})" if a["level"] else a["name"]
                 for a in driver.accounts() if a["name"] not in known]
        if extra:
            return f"Also on this camera: {', '.join(extra)[:200]}. Remove any you do not need."
        return "None."

    def _streams(self, driver: Driver, proposal: list) -> str:
        found = identify.identify(self.host, driver.username, driver.password,
                                  self.found["family"])
        if not found["ok"]:
            raise SetupError(found["error"])
        login, words = (driver.username, driver.password), ""
        main = found["channels"][0]["main_url"]
        if self.viewer and not self.failed("Viewer account") and main:
            if rtsp.describe(main, *self.viewer)["status"] == rtsp.OK:
                login = self.viewer
            else:
                words = " The viewer account cannot watch yet, so the administrator's is used."
        for channel in found["channels"]:
            proposal.append({**channel, "username": login[0], "password": login[1],
                             "allow_self_signed": self.profile["self_signed"],
                             "model": " ".join(x for x in (self.info.get("maker"),
                                                           self.info.get("model")) if x)[:120]})
        count = len(proposal)
        return f"{count} stream{'s' if count > 1 else ''} found.{words}"

    def _move(self, driver: Driver) -> str:
        p = self.profile
        dhcp = p["addressing"] == "dhcp"
        words = driver.set_address(Address(dhcp=dhcp, ip=self.new_ip, prefix=p["prefix"],
                                           gateway=p["gateway"], dns=p["dns"]))
        mac = self.info.get("mac", "")
        now = self._find(mac, "" if dhcp else self.new_ip)
        if now:
            self.moved_to = now
            return f"The camera is at {now} now."
        if not dhcp:
            self.moved_to = self.new_ip
        if self.port:
            return ("Set. The camera gets its address from the network it is installed on."
                    if dhcp else f"Set to {self.new_ip}.")
        return f"{words} It has not been seen at a new address yet.".strip()

    def _find(self, mac: str, expected: str) -> str:
        """Where the camera is after a move, once it answers there."""
        if self.port:
            if not expected:
                return ""
            try:
                cameraport.ask({"cmd": "look", "ip": expected})
            except cameraport.PortError:
                return ""
        elif not expected:
            return ""  # the network decides; the next search finds it by its MAC
        until = time.monotonic() + MOVE_WAIT
        while time.monotonic() < until:
            time.sleep(3)
            if self.port:
                if cameraport.device(self.host).get("ip") == expected:
                    return expected
            else:
                from ..discovery import lanscan
                if lanscan._open_ports(expected, 1.5):
                    seen = neighbors.mac_of(expected)
                    if not mac or not seen or seen == mac:
                        return expected
                    raise SetupError(f"Another device already uses {expected}.")
        return ""

    moved_to = ""

    def _save(self, proposal: list) -> str:
        """Add the camera to Live View at the address it will be used at."""
        where = self.moved_to or ("" if self.port else self.host)
        if not where:
            return ("- It has no address on your network yet. Install it and search the network: "
                    "it is recognised there and added with its login.")
        saved = []
        for number, channel in enumerate(proposal, 1):
            name = self.name or channel["name"] or "Camera"
            if len(proposal) > 1:
                name = f"{name} {number}"
            camera = cameras.add({**channel, "name": name})
            if where != self.host:
                camera = cameras.rehost(camera["id"], where) or camera
            if self.info.get("mac"):
                cameras.learn_mac(camera["id"], self.info["mac"])
            saved.append(camera["id"])
        self.camera_id = saved[0]
        self.saved = saved
        return f"Added as {self.name}." if self.name else "Added."

    saved: list = []

    def _record(self, driver: Optional[Driver]) -> None:
        login = next((c["name"] for c in credentials.list_public()
                      if c["id"] == self.profile["login_id"]), "")
        locked = driver is not None and not self.failed("Administrator password") and any(
            s["label"] in ("First password", "Administrator password") for s in self.steps)
        viewer = self.viewer[0] if driver and self.viewer and not self.failed(
            "Viewer account") else ""
        notes = "; ".join(f"{s['label']}: {s['detail']}" for s in self.steps
                          if s["status"] == FAILED)
        servicelog.add(
            "Commissioned", self.result, self.steps, profile=self.profile["name"],
            name=self.name, address=self.moved_to or self.before,
            previous_address=self.before if self.moved_to and self.moved_to != self.before else "",
            mac=self.info.get("mac") or self.found.get("mac") or "",
            maker=self.info.get("maker") or self.found.get("maker") or "",
            **{k: self.info.get(k) or self.found.get(k) or "" for k in
               ("model", "serial", "firmware")},
            login=f"{login} ({driver.username})" if locked else "",
            login_id=self.profile["login_id"] if locked else "",
            username=driver.username if locked else "", viewer=viewer, notes=notes)


def static_addresses(profile: dict, count: int) -> list:
    """Addresses for ``count`` cameras, passing over ones already spoken for."""
    taken = {cameras.stream_host(c) for c in cameras.list_cameras()}
    taken |= {r.get("address") for r in servicelog.entries()
              if r.get("action") == "Commissioned" and r.get("result") != "Failed"}
    taken |= set(neighbors.table())
    return profiles.addresses(profile, count, taken)
