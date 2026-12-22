"""Measure the path to a camera: does it answer, how fast, and does it lose
packets. ICMP where the system lets an ordinary account send it, and TCP
connections where it does not."""
from __future__ import annotations

import os
import select
import socket
import struct
import time
from statistics import median


def _checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def _echo(seq: int, size: int) -> bytes:
    body = os.urandom(8) + b"\x55" * max(0, size - 8)
    head = struct.pack("!BBHHH", 8, 0, 0, 0, seq)
    return struct.pack("!BBHHH", 8, 0, _checksum(head + body), 0, seq) + body


def ping(ip: str, count: int = 20, size: int = 56, spacing: float = 0.05,
         timeout: float = 1.0) -> dict | None:
    """``{sent, lost, median_ms, worst_ms}``, or None when ICMP is not allowed."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
    except OSError:
        return None
    sent: dict[int, float] = {}
    times: dict[int, float] = {}
    with sock:
        sock.setblocking(False)
        next_at, seq = time.monotonic(), 0
        end = next_at + count * spacing + timeout
        while time.monotonic() < end and len(times) < count:
            now = time.monotonic()
            if seq < count and now >= next_at:
                try:
                    sock.sendto(_echo(seq, size), (ip, 0))
                except OSError:
                    pass
                sent[seq] = time.monotonic()
                seq, next_at = seq + 1, next_at + spacing
            wait = max(0.0, min(end, next_at if seq < count else end) - time.monotonic())
            if select.select([sock], [], [], min(wait, 0.2))[0]:
                try:
                    data, _ = sock.recvfrom(4096)
                except OSError:
                    continue
                if len(data) >= 8 and data[0] == 0:
                    number = struct.unpack_from("!H", data, 6)[0]
                    if number in sent and number not in times:
                        times[number] = (time.monotonic() - sent[number]) * 1000
    return _summary(count, list(times.values()))


def connect_times(ip: str, port: int, count: int = 10, timeout: float = 1.0) -> dict:
    """The same measure with TCP connections to a port that is open."""
    times = []
    for _ in range(count):
        begun = time.monotonic()
        try:
            with socket.create_connection((ip, port), timeout=timeout):
                times.append((time.monotonic() - begun) * 1000)
        except OSError:
            pass
        time.sleep(0.05)
    return _summary(count, times)


def _summary(count: int, times: list) -> dict:
    return {"sent": count, "lost": count - len(times),
            "median_ms": round(median(times), 1) if times else None,
            "worst_ms": round(max(times), 1) if times else None}
