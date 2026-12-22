"""Shared Jinja2 templates instance and the base render context.

Every page renders with ``base_context(request)`` merged in, so base.html can
read the app version, the display/kiosk settings, and whether the settings area
is currently locked, without each router rebuilding it.
"""
from __future__ import annotations

import re
import secrets
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

from .config import settings, APP_NAME, APP_VERSION
from .uibroker_theme import color_scheme, html_attrs

_TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATE_DIR))


# The pages behind the settings password. The live view is never one of them.
_SETUP_PAGE_RE = re.compile(
    r"^/(settings|system|layouts|cameras(/[A-Za-z0-9_]+)?|commissioning|profiles|diagnostics"
    r"|networks|camera-port|logins|service-log)$")
_LOOPBACK = ("127.0.0.1", "::1")


def is_setup_page(path: str) -> bool:
    return bool(_SETUP_PAGE_RE.match(path or ""))


def on_device_screen(request: Request) -> bool:
    """True for a browser on this Pi itself: its kiosk, or the DDT launcher."""
    client = request.client.host if request.client else ""
    return client in _LOOPBACK and settings.is_pi_effective()


def signed_in(request: Request) -> bool:
    """True when this browser gave the settings password, since the last time
    every sign-in was ended."""
    return request.session.get("settings_auth") == (settings.session_epoch or True)


def sign_in(request: Request) -> None:
    request.session["settings_auth"] = settings.session_epoch or True


def end_sign_ins() -> None:
    """Make every sign-in so far worthless.

    Browsers send a cookie to every port of a host. A camera whose own page was
    passed through (relay.py) has seen GlanceCam's, so it must not stay good.
    """
    try:
        settings.save({"session_epoch": secrets.token_hex(8)})
    except OSError:
        pass  # a read-only data folder: the live value is not changed either


def settings_locked(request: Request) -> bool:
    """True when the settings area requires a login for this request.

    A password must be set, and the client must be neither logged in this
    session nor on loopback (the local kiosk is always trusted).
    """
    if not settings.settings_password:
        return False
    if signed_in(request):
        return False
    client = request.client.host if request.client else ""
    if client in _LOOPBACK:
        return False
    return True


def base_context(request: Request, page: str = "") -> dict:
    """Context shared by every template render. ``page`` marks the menu entry."""
    return {
        "request": request,
        "app_name": settings.app_name or APP_NAME,
        "app_version": APP_VERSION,
        "page": page,
        "uibroker_attrs": html_attrs(request.cookies),
        "uibroker_scheme": color_scheme(request.cookies),
        "is_pi": settings.is_pi_effective(),
        "device_screen": on_device_screen(request),
        "fullscreen_uses_main": settings.fullscreen_uses_main,
        "snapshot_refresh_seconds": settings.snapshot_refresh_seconds,
        "go2rtc_public_path": settings.go2rtc_public_path,
        "settings_locked": settings_locked(request),
        "settings_password_set": bool(settings.settings_password),
        "signed_in": bool(settings.settings_password and signed_in(request)),
    }
