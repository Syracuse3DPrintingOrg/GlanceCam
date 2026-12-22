"""Bounded still-image fetches from a camera.

A snapshot address is whatever the user (or a discovery probe) supplied, and
the device behind it decides what comes back: a JPEG, a login page, or a video
stream that never ends. Every server-side still fetch goes through here so it
reads at most ``MAX_BYTES``, gives up after ``DEADLINE`` seconds overall, and
only ever hands a browser bytes that are a picture, labelled as one.
"""
from __future__ import annotations

import asyncio
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

# Larger than any camera still (a 4K JPEG is a few MB), small enough that a
# stream posing as a snapshot cannot fill memory.
MAX_BYTES = 12 * 1024 * 1024
# Whole-request budget. httpx timeouts are per read, so a slow endless body
# would never trip them on its own.
DEADLINE = 10.0

NOSNIFF = {"X-Content-Type-Options": "nosniff"}


class SnapshotError(OSError):
    """The fetch was cut short: too large, or past the deadline."""


def image_type(data: bytes) -> Optional[str]:
    """The media type of ``data`` judged by its first bytes, or None.

    The camera's own Content-Type header is not trusted: what a browser is told
    comes from the bytes. Pure, so it is unit tested on its own.
    """
    if not data:
        return None
    if data[:2] == b"\xff\xd8":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:2] == b"BM":
        return "image/bmp"
    return None


async def fetch(client: httpx.AsyncClient, url: str, auth=None,
                max_bytes: int = MAX_BYTES,
                deadline: float = DEADLINE) -> tuple[int, bytes]:
    """GET ``url`` and return ``(status_code, body)`` within the size and time caps.

    Raises ``SnapshotError`` when the body passes ``max_bytes`` or the whole
    request passes ``deadline``; httpx errors propagate as usual, so a caller's
    ``except (httpx.HTTPError, OSError)`` covers every failure.
    """
    async def _read() -> tuple[int, bytes]:
        async with client.stream("GET", url, auth=auth) as resp:
            chunks: list[bytes] = []
            size = 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    raise SnapshotError("The response is too large to be a snapshot.")
                chunks.append(chunk)
            return resp.status_code, b"".join(chunks)

    try:
        return await asyncio.wait_for(_read(), timeout=deadline)
    except asyncio.TimeoutError:
        raise SnapshotError("The snapshot took too long to arrive.") from None


def with_reolink_login(url: str, username: str, password: str) -> str:
    """Reolink's snapshot call takes its login in the query, not a header."""
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    names = {k.lower(): v for k, v in query}
    if (not username or not parts.path.endswith("/cgi-bin/api.cgi")
            or names.get("cmd", "").lower() != "snap" or "user" in names
            or "token" in names):
        return url
    query += [("user", username), ("password", password)]
    return urlunsplit(parts._replace(query=urlencode(query)))


async def fetch_picture(client: httpx.AsyncClient, url: str, username: str = "",
                        password: str = "") -> Optional[tuple[str, bytes]]:
    """``(media_type, body)`` of a snapshot, or None when there is no picture.

    Cameras ask for the login in different ways, so a 401 moves on to the next
    one: digest (which starts without a login), then basic.
    """
    url = with_reolink_login(url, username, password)
    ways = [httpx.DigestAuth(username, password),
            httpx.BasicAuth(username, password)] if username else [None]
    for auth in ways:
        status, body = await fetch(client, url, auth=auth)
        media = image_type(body) if status == 200 else None
        if media:
            return media, body
        if status != 401:
            return None
    return None
