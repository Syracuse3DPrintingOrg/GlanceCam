"""The list of networks, finding more of them, and cameras outside all of them."""
import ipaddress
import json
import struct

import pytest

from app.services import cameras, networks
from app.services.discovery import announce, lanscan, search


@pytest.fixture
def here(data_dir, monkeypatch):
    monkeypatch.setattr(lanscan, "named_interfaces",
                        lambda: [("eth0", "192.168.1.20", "192.168.1.0/24")])
    return data_dir


def test_connected_networks_are_listed_and_searched_without_being_saved(here):
    cameras.add({"name": "A", "main_url": "rtsp://192.168.1.9/x"})
    row, = networks.listing()
    assert (row["cidr"], row["interface"], row["search"], row["cameras"]) == (
        "192.168.1.0/24", "eth0", True, 1)
    assert networks.chosen() == ["192.168.1.0/24"] and not (here / "networks.json").exists()


def test_adding_naming_leaving_out_and_removing(here):
    networks.add("10.0.20.7/24", "Cameras")
    assert networks.chosen() == ["192.168.1.0/24", "10.0.20.0/24"]
    networks.change("192.168.1.0/24", search=False, name="Office")
    assert networks.chosen() == ["10.0.20.0/24"]
    assert networks.listing()[0]["name"] == "Office"
    assert networks.remove("10.0.20.0/24") and not networks.remove("10.0.20.0/24")
    assert [r["cidr"] for r in networks.listing()] == ["192.168.1.0/24"]


@pytest.mark.parametrize("bad", ("", "nonsense", "8.8.8.0/24", "10.0.0.0/8",
                                 "10.0.1.0/24 10.0.9.0/24"))
def test_what_cannot_be_a_network_is_refused(here, bad):
    with pytest.raises(ValueError):
        networks.add(bad)


def test_ranges_kept_by_an_earlier_version_carry_over(here, monkeypatch):
    monkeypatch.setattr(networks.settings, "camera_networks", "10.0.20.0/24, 10.0.30.0/24")
    assert networks.chosen() == ["192.168.1.0/24", "10.0.20.0/24", "10.0.30.0/24"]
    networks.remove("10.0.30.0/24")
    assert networks.chosen() == ["192.168.1.0/24", "10.0.20.0/24"]


def test_finding_networks_and_not_believing_a_firewall():
    real = {"192.168.50.1", "10.0.20.254", "192.168.60.1"}

    def ask(hosts):
        # 192.168.60.* answers for every address, whoever lives there.
        return {h for h in hosts if h in real or h.startswith("192.168.60.")}
    seen = []
    found = networks.find(["192.168.1.0/24"], lambda d, t: seen.append((d, t)), ask)
    assert found == ["10.0.20.0/24", "192.168.50.0/24"]
    assert seen[-1][0] == seen[-1][1] > 1000


def test_candidates_look_beside_the_networks_that_are_known():
    hosts = networks.candidates(["10.44.7.0/24"])
    assert "10.44.8.1" in hosts and "10.45.7.1" in hosts and "192.168.0.254" in hosts
    assert "10.44.7.1" not in hosts and len(hosts) == len(set(hosts))


def test_a_refused_connection_proves_a_router_is_there():
    assert networks.answering(["127.0.0.1"], timeout=1.0) == {"127.0.0.1"}


# --- cameras that announce themselves ----------------------------------------

HIK = """<?xml version="1.0" encoding="UTF-8"?>
<ProbeMatch><Uuid>F9</Uuid><Types>inquiry</Types><DeviceType>142378</DeviceType>
<DeviceDescription>DS-2CD2320D-I</DeviceDescription><DeviceSN>DS-2CD2320D-I2018</DeviceSN>
<HttpPort>80</HttpPort><MAC>44-47-cc-00-00-01</MAC><IPv4Address>192.168.1.64</IPv4Address>
<IPv4SubnetMask>255.255.255.0</IPv4SubnetMask><DHCP>false</DHCP>
<SoftwareVersion>V5.5.6build 180326</SoftwareVersion><Activated>false</Activated>
<HCPlatformEnable>flase</HCPlatformEnable></ProbeMatch>"""
DAHUA = {"mac": "08:ed:ed:00:00:02", "method": "client.notifyDevInfo", "params": {"deviceInfo": {
    "DeviceClass": "IPC", "DeviceType": "IPC-HDW1431T1-S4", "HttpPort": 80, "IPv4Address": {
        "DhcpEnable": True, "IPAddress": "192.168.124.17"}, "Init": 2714, "Vendor": "Private",
    "SerialNo": "6C01", "Version": "2.800"}}}


def test_reading_a_hikvision_answer():
    got = announce.parse_hik(HIK.encode())
    assert (got["ip"], got["mac"], got["state"], got["dhcp"]) == (
        "192.168.1.64", "44:47:cc:00:00:01", "new", "no")
    old = HIK.replace("<Activated>false</Activated>", "")
    assert announce.parse_hik(old.encode())["state"] == ""


def test_reading_a_dahua_answer():
    body = json.dumps(DAHUA).encode() + b"\n\0"
    got = announce.parse_dahua(struct.pack("<I4sIIIIII", 32, b"DHIP", 0, 0, len(body), 0,
                                           len(body), 0) + body)
    assert (got["maker"], got["model"], got["state"], got["dhcp"]) == (
        "Dahua", "IPC-HDW1431T1-S4", "ready", "yes")


@pytest.mark.parametrize("junk", (b"", b"<x", b"{", b'{"params": 3}', b"\xff\xfe\x00{}",
                                  b'<ProbeMatch><IPv4Address>8.8.8.8</IPv4Address></ProbeMatch>',
                                  HIK.replace("44-47-cc-00-00-01", "nope").encode()))
def test_anything_else_sent_to_the_group_is_ignored(junk):
    assert announce.parse_hik(junk) is None and announce.parse_dahua(junk) is None


def test_the_question_dahua_cameras_answer():
    ask = announce.dahua_question()
    assert ask[:8] == b"\x20\0\0\0DHIP" and len(ask) == 32 + 64


def test_new_cameras_outside_the_network_and_sharing_an_address():
    nets = [ipaddress.ip_network("10.0.0.0/24")]
    new = announce.parse_hik(HIK.encode())
    twin = {**new, "mac": "44:47:cc:00:00:02"}
    inside = {**new, "ip": "10.0.0.9", "mac": "44:47:cc:00:00:03", "state": "ready"}
    rows = search.merge([], [], {}, nets, [new, twin, inside], nets)
    assert [(r["ip"], r["kind"], r["sharing"]) for r in rows] == [
        ("10.0.0.9", "camera", 1), ("192.168.1.64", "outside", 2), ("192.168.1.64", "outside", 2)]
    # A saved camera at the same number in this network is another device.
    saved = [{"id": "cam_1", "name": "Door", "mac": "", "ip": "192.168.1.64"},
             {"id": "cam_2", "name": "Gate", "mac": "44:47:cc:00:00:02", "ip": "10.0.0.44"}]
    marked = search.match_saved(rows, saved)
    assert [len(r["cameras"]) for r in marked] == [0, 0, 1]


def test_a_commissioned_camera_is_named():
    rows = [{"mac": "44:47:cc:00:00:01"}, {"mac": ""}]
    got = search.match_commissioned(rows, {"44:47:cc:00:00:01": {"id": "log_1", "name": "Gate"}})
    assert got[0]["commissioned"] == {"id": "log_1", "name": "Gate"}
    assert got[1]["commissioned"] is None
