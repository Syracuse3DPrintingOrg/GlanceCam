"""Settings pages plus the settings-save and login/logout API.

The auth gate itself lives in main.py middleware; these routes just render the
pages and accept the saves. ``/api/settings`` applies only the user-facing
fields present in the payload (exclude-unset semantics), so a per-section Save
posts just its own fields without clobbering the rest.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..config import settings
from ..passwords import looks_hashed, verify_secret
from ..templating import base_context, is_setup_page, templates

router = APIRouter(tags=["settings"])

# The settings keys the settings page is allowed to write. secret_key and the
# camera list are managed elsewhere, so they are not accepted here.
_USER_SETTABLE = {
    "app_name",
    "fullscreen_uses_main",
    "snapshot_refresh_seconds",
    "kiosk_rotation",
    "is_pi",
    "settings_password",
    "go2rtc_url",
    "go2rtc_public_path",
}


_ROTATIONS = (0, 90, 180, 270)
# The path the grid opens its streams under: one or more plain segments on this
# origin ("/go2rtc"), never another host.
_PUBLIC_PATH_RE = re.compile(r"^(/[A-Za-z0-9._~-]+)+$")


def _text_problem(data: dict) -> str:
    """A user-forward problem with one of the text settings, or "" when fine.

    Pure, so the rules are unit tested without a request.
    """
    name = data.get("app_name")
    if name is not None and (not isinstance(name, str) or len(name) > 80):
        return "That name cannot be used. Keep it under 80 characters."
    url = data.get("go2rtc_url")
    if url is not None and not (isinstance(url, str) and len(url) <= 2048
                                and url.lower().startswith(("http://", "https://"))):
        return "The stream engine address must start with http:// or https://."
    path = data.get("go2rtc_public_path")
    if path is not None and not (isinstance(path, str) and len(path) <= 200
                                 and _PUBLIC_PATH_RE.match(path)):
        return "The stream path must look like /go2rtc."
    return ""


@router.get("/settings")
async def settings_page(request: Request):
    ctx = base_context(request, page="settings")
    ctx["settings"] = settings
    return templates.TemplateResponse(request, "settings.html", ctx)


@router.get("/login")
async def login_page(request: Request):
    ctx = base_context(request)
    wanted = request.query_params.get("next", "")
    # Only the app's own pages, so a link cannot send someone elsewhere.
    ctx["next_page"] = wanted if is_setup_page(wanted) else "/cameras"
    return templates.TemplateResponse(request, "login.html", ctx)


@router.post("/api/settings")
async def save_settings(request: Request):
    """Persist the user-facing settings fields present in the payload."""
    try:
        payload = await request.json()
    except ValueError:
        form = await request.form()
        payload = dict(form)
    if not isinstance(payload, dict):
        return JSONResponse({"detail": "Invalid settings payload."}, status_code=400)

    data = {k: v for k, v in payload.items() if k in _USER_SETTABLE}
    # An empty password field means "leave the password as it is", never "clear
    # it": clearing is a distinct explicit action, not an accidental blank save.
    if "settings_password" in data and data["settings_password"] == "":
        data.pop("settings_password")
    if "settings_password" in data:
        pw = data["settings_password"]
        # The stored form of a password starts with this prefix, so a new
        # password that does would be kept as typed and never match again.
        if not isinstance(pw, str) or looks_hashed(pw) or len(pw) > 1024:
            return JSONResponse(
                {"detail": "That password cannot be used. Choose a different one."},
                status_code=400)
    # Clearing the password is that explicit action: the payload must say so.
    if str(payload.get("settings_password_clear", "")).lower() in ("1", "true", "on", "yes"):
        data["settings_password"] = ""
    # Coerce the checkbox/number fields that arrive as strings from a plain form.
    for bool_key in ("fullscreen_uses_main", "is_pi"):
        if bool_key in data:
            data[bool_key] = str(data[bool_key]).lower() in ("1", "true", "on", "yes")
    for int_key in ("snapshot_refresh_seconds", "kiosk_rotation"):
        if int_key in data:
            try:
                data[int_key] = int(data[int_key])
            except (TypeError, ValueError, OverflowError):
                data.pop(int_key)
    if "snapshot_refresh_seconds" in data:
        data["snapshot_refresh_seconds"] = max(2, min(data["snapshot_refresh_seconds"], 86400))
    if data.get("kiosk_rotation", 0) not in _ROTATIONS:
        data.pop("kiosk_rotation")
    problem = _text_problem(data)
    if problem:
        return JSONResponse({"detail": problem}, status_code=400)

    settings.save(data)
    if data.get("settings_password"):
        # Whoever sets the password stays signed in with it.
        request.session["settings_auth"] = True
    return {"ok": True}


@router.post("/api/login")
async def login(request: Request):
    try:
        payload = await request.json()
    except ValueError:
        form = await request.form()
        payload = dict(form)
    password = str(payload.get("password", "")) if isinstance(payload, dict) else ""
    if not settings.settings_password:
        # No password configured: nothing to log into. Treat as already open.
        request.session["settings_auth"] = True
        return {"ok": True}
    if verify_secret(password, settings.settings_password):
        request.session["settings_auth"] = True
        return {"ok": True}
    return JSONResponse({"ok": False, "detail": "That password did not match."},
                        status_code=401)


@router.post("/api/logout")
async def logout(request: Request):
    request.session.pop("settings_auth", None)
    return {"ok": True}
