"""Get into one camera, with as few attempts as it takes.

The first login the camera accepts is used for everything after. A camera that
is still waiting for its first password gets the one from the profile. Factory
logins are tried only when asked for, only the ones published for that maker,
and no more than ``factory.MAX_TRIES`` in half an hour.
"""
from __future__ import annotations

from typing import Optional

from . import assess, factory
from .axis_driver import AxisDriver
from .base import Driver, LoginRefused, NotOffered, SetupError
from .dahua_driver import DahuaDriver
from .hikvision_driver import HikvisionDriver
from .onvif_driver import OnvifDriver
from .reolink_driver import ReolinkDriver

DRIVERS = {"hikvision": HikvisionDriver, "dahua": DahuaDriver, "axis": AxisDriver,
           "reolink": ReolinkDriver}
# Kinds of login a request may ask for.
FACTORY, GIVEN = "factory", "given"


def _try(found: dict, username: str, password: str, self_signed: bool) -> tuple:
    """``(driver, info)`` signed in with one login. One attempt: a second
    interface is asked only when the first does not exist, never after a no."""
    host, ports = found["host"], found["ports"]
    kinds = [DRIVERS[found["family"]]] if found["family"] in DRIVERS else []
    trouble: Optional[SetupError] = None
    for kind in (*kinds, OnvifDriver):
        extra = {}
        if kind is OnvifDriver:
            extra["xaddr"] = assess.onvif_address(host, ports)
            if not extra["xaddr"]:
                break
        driver = kind(host, username, password, ports=ports, self_signed=self_signed, **extra)
        try:
            return driver, driver.info()
        except LoginRefused:
            driver.close()
            raise
        except SetupError as exc:
            driver.close()
            trouble = trouble or exc
    raise trouble or NotOffered(
        "GlanceCam cannot set this camera up over the network: it offers neither ONVIF nor "
        "an interface GlanceCam knows. Use the camera's own page.")


def first_password(found: dict, password: str, self_signed: bool) -> tuple:
    """Set the first password on a camera that has none. ``(driver, info)``."""
    kind = DRIVERS.get(found["family"])
    if kind is None or not hasattr(kind, "first_account"):
        raise NotOffered("This camera's first password has to be set on its own page.")
    driver: Driver = kind(found["host"], "", "", ports=found["ports"], self_signed=self_signed)
    try:
        driver.first_account(password)
        return driver, driver.info()
    except SetupError:
        driver.close()
        raise


def sign_in(found: dict, how: str, username: str = "", password: str = "",
            self_signed: bool = False) -> tuple:
    """``(driver, info, words)`` for a camera that has a password already.

    ``words`` say which login it was, never the password. Raises LoginRefused
    or another SetupError.
    """
    if how != FACTORY:
        if not username:
            raise SetupError("Enter the camera's username and password.")
        driver, info = _try(found, username, password, self_signed)
        return driver, info, f"Signed in as {username}."

    set_up = found["state"] == assess.READY
    pairs = factory.logins(found["maker"], set_up)
    if not pairs and set_up:
        raise SetupError("This camera has been set up before, so its factory login is gone. "
                         "Enter its login, or reset the camera to its factory settings.")
    if not pairs and not found["maker"]:
        raise SetupError("The maker of this camera is not known, so no factory login was "
                         "tried. Choose the maker, or enter the camera's login.")
    if not pairs:
        raise SetupError(f"{found['maker']} cameras have no factory login. Enter the login, or "
                         "reset the camera to set it up again.")
    key = found["mac"] or found["host"]
    for number, (user, pw) in enumerate(pairs[:factory.MAX_TRIES], 1):
        if not factory.allow(key):
            raise SetupError(f"This camera has had {factory.MAX_TRIES} factory login attempts. "
                             f"More are possible in {factory.wait_minutes(key)} minutes; until "
                             "then, enter its login.")
        try:
            driver, info = _try(found, user, pw, self_signed)
        except LoginRefused as exc:
            if "locked" in str(exc) or "pause" in str(exc):
                raise  # the camera said stop
            if number == min(len(pairs), factory.MAX_TRIES):
                raise LoginRefused(f"None of the factory logins for {found['maker']} work. "
                                   "The camera already has a password.") from None
            continue
        factory.accepted(key)
        return driver, info, f"Signed in with the factory login ({user})."
    raise LoginRefused("The camera did not accept a factory login.")
