"""Merging what each discovery method saw, and recognising saved cameras."""
import ipaddress

import pytest

from app.services.discovery import lanscan, neighbors, search

_NETS = [ipaddress.ip_network("192.168.1.0/24")]
_HIK = next(p for p, m in neighbors._makers().items() if m == "Hikvision")
_HIK_MAC = ":".join([_HIK[:2], _HIK[2:4], _HIK[4:], "01", "02", "03"])


def _found(ip, ports, **kw):
    return {**lanscan._proposal(ip, ports, kw.pop("snapshot", ""), 554 in ports,
                                kw.pop("auth", False), kw.pop("brand", ""), None), **kw}


def test_one_row_per_device():
    rows = search.merge(
        [_found("192.168.1.9", [554, 80])],
        [{"ip": "192.168.1.9", "name": "Porch", "hardware": "IPC-1", "xaddr": "http://192.168.1.9/x"}],
        {"192.168.1.9": _HIK_MAC}, _NETS)
    assert len(rows) == 1
    row = rows[0]
    assert (row["name"], row["model"], row["brand"], row["kind"]) == (
        "Porch", "IPC-1", "Hikvision", "camera")
    assert row["mac"] == _HIK_MAC and row["ports"] == [554, 80]


def test_a_login_page_or_a_relay_is_only_possible():
    rows = search.merge([_found("192.168.1.7", [80], auth=True), _found("192.168.1.8", [8554])],
                        [], {}, _NETS)
    assert [r["kind"] for r in rows] == ["possible", "possible"]


def test_a_camera_that_offers_nothing_is_still_listed():
    rows = search.merge([], [], {"192.168.1.30": _HIK_MAC, "10.9.9.9": _HIK_MAC,
                                 "192.168.1.31": "02:00:00:00:00:01"}, _NETS)
    assert [(r["ip"], r["kind"]) for r in rows] == [("192.168.1.30", "nostream")]


def test_saved_moved_and_replaced():
    rows = [{"ip": "192.168.1.5", "mac": "aa:aa:aa:aa:aa:aa"},
            {"ip": "192.168.1.6", "mac": "bb:bb:bb:bb:bb:bb"}]
    saved = [{"id": "c1", "name": "Door", "ip": "192.168.1.5", "mac": ""},
             {"id": "c2", "name": "Yard", "ip": "192.168.1.9", "mac": "bb:bb:bb:bb:bb:bb"},
             {"id": "c3", "name": "Shed", "ip": "192.168.1.6", "mac": "cc:cc:cc:cc:cc:cc"}]
    a, b = search.match_saved(rows, saved)
    assert [c["id"] for c in a["cameras"]] == ["c1"] and not a["moved"]
    assert [c["id"] for c in b["moved"]] == ["c2"]
    assert [c["id"] for c in b["replaced"]] == ["c3"] and not b["cameras"]


def test_ranges_are_private_and_bounded():
    assert [str(n) for n in lanscan.parse_ranges("192.168.1.0/24, 10.0.5.0/24")] == [
        "10.0.5.0/24", "192.168.1.0/24"]
    assert [str(n) for n in lanscan.parse_ranges("192.168.1.5/24")] == ["192.168.1.0/24"]
    for bad in ("8.8.8.0/24", "127.0.0.0/24", "169.254.0.0/24", "nope", "10.0.0.0/16"):
        with pytest.raises(ValueError):
            lanscan.parse_ranges(bad)


def test_neighbour_tables():
    arp = ("IP address HW type Flags HW address Mask Device\n"
           "192.168.1.5 0x1 0x2 AA:BB:CC:00:00:01 * eth0\n"
           "192.168.1.6 0x1 0x0 00:00:00:00:00:00 * eth0\n")
    assert neighbors.parse_proc_arp(arp) == {"192.168.1.5": "aa:bb:cc:00:00:01"}
    assert neighbors.parse_arp_command("  192.168.1.5   aa-bb-cc-00-00-01   dynamic") == {
        "192.168.1.5": "aa:bb:cc:00:00:01"}
    # One MAC for several addresses is a router, not a camera.
    assert neighbors.without_shared({"a": "m1", "b": "m1", "c": "m2"}) == {"c": "m2"}
