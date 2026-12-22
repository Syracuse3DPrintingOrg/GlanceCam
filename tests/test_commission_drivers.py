"""Each maker's driver against a stand-in that behaves as its documents say."""
import pytest
from fake_cameras import LOCK_AFTER, Axis, Dahua, Hikvision, Onvif, Reolink, client

from app.services.commission import reolink_driver
from app.services.commission.axis_driver import AxisDriver
from app.services.commission.base import (Address, LoginRefused, NotOffered, SetupError,
                                          dst_rule, mask, posix_tz, utc_offset_minutes)
from app.services.commission.dahua_driver import DahuaDriver, setup_state
from app.services.commission.hikvision_driver import HikvisionDriver, zone_text
from app.services.commission.onvif_driver import OnvifDriver, hostname
from app.services.commission.reolink_driver import ReolinkDriver

GOOD = "Harbour-View-26!"   # 16 characters: every maker takes it
STATIC = Address(dhcp=False, ip="10.0.5.20", prefix=23, gateway="10.0.4.1", dns="10.0.4.2")
CASES = {
    "hikvision": (lambda: Hikvision(True, "Old12345"), HikvisionDriver, "admin", "Old12345"),
    "dahua": (Dahua, DahuaDriver, "admin", "admin"),
    "axis": (lambda: Axis("Old-Password-2026"), AxisDriver, "root", "Old-Password-2026"),
    "reolink": (Reolink, ReolinkDriver, "admin", ""),
    "onvif": (Onvif, OnvifDriver, "admin", "123456"),
}


def signed_in(kind, password=None):
    make, driver, user, old = CASES[kind]
    fake = make()
    extra = {"xaddr": "http://camera/onvif/device_service"} if kind == "onvif" else {}
    return fake, driver("camera", user, old if password is None else password,
                        ports=[80], client=client(fake), **extra)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(reolink_driver.time, "sleep", lambda _s: None)


@pytest.mark.parametrize("kind", CASES)
def test_reads_what_the_camera_is(kind):
    fake, driver = signed_in(kind)
    info = driver.info()
    assert info["model"] and info["serial"] and info["firmware"] and len(info["mac"]) == 17
    assert fake.refused == 0


@pytest.mark.parametrize("kind", CASES)
def test_a_wrong_login_is_one_refusal(kind):
    fake, driver = signed_in(kind, "not-the-password")
    with pytest.raises(LoginRefused):
        driver.info()
    assert fake.refused == 1


@pytest.mark.parametrize("kind", ("hikvision", "reolink"))
def test_a_locked_camera_says_so(kind):
    fake, driver = signed_in(kind)
    fake.refused, fake.locked = LOCK_AFTER, True
    with pytest.raises(LoginRefused, match="locked"):
        driver.info()


@pytest.mark.parametrize("kind", CASES)
def test_changes_the_password_and_goes_on_with_the_new_one(kind):
    fake, driver = signed_in(kind)
    driver.info()
    driver.set_password(GOOD)
    user = CASES[kind][2]
    assert fake.users[user][0] == GOOD and driver.password == GOOD
    driver.info()
    assert fake.refused == 0


@pytest.mark.parametrize("kind", CASES)
def test_adds_a_viewer_once_and_updates_it_after(kind):
    fake, driver = signed_in(kind)
    driver.info()
    driver.add_viewer("viewer", GOOD)
    assert fake.users["viewer"][0] == GOOD
    assert fake.users["viewer"][1].lower() in ("viewer", "user", "guest")
    driver.add_viewer("viewer", GOOD[::-1] + "")
    assert fake.users["viewer"][0] == GOOD[::-1]
    levels = {a["name"]: a["level"] for a in driver.accounts()}
    assert levels[CASES[kind][2]] == "Administrator" and len(levels) == 2


@pytest.mark.parametrize("kind", CASES)
def test_sets_clock_and_address(kind):
    fake, driver = signed_in(kind)
    driver.info()
    assert "time.example.net" in driver.set_clock("time.example.net", "America/New_York")
    driver.set_address(STATIC)
    seen = str(fake.set) + str(getattr(fake, "config", ""))
    assert "10.0.5.20" in seen
    assert fake.refused == 0


def test_hikvision_first_password_is_sealed_and_kept():
    fake = Hikvision()
    driver = HikvisionDriver("camera", "", "", ports=[80], client=client(fake))
    driver.first_account(GOOD)
    assert fake.active and fake.users["admin"][0] == GOOD
    assert driver.info()["model"] == "DS-2CD2083G2" and fake.refused == 0


def test_hikvision_refuses_a_password_it_could_not_take():
    fake = Hikvision()
    driver = HikvisionDriver("camera", "", "", ports=[80], client=client(fake))
    with pytest.raises(SetupError, match="8 to 16"):
        driver.first_account("a-password-of-more-than-16")
    assert not fake.calls


def test_hikvision_turns_off_what_is_on_and_restarts_for_an_address():
    fake, driver = signed_in("hikvision")
    assert driver.close_services() == "Turned off: cloud access, UPnP."
    assert not any(fake.on.values())
    assert driver.close_services() == "Nothing was on."
    driver.set_name("Front <Door>")
    assert fake.name == "Front &lt;Door&gt;"
    assert "restarts" in driver.set_address(STATIC)
    assert fake.set["address"]["subnetMask"] == "255.255.254.0" and fake.set["restarted"]


def test_dahua_first_password_and_a_camera_that_already_has_one():
    fake = Dahua(init=1)
    driver = DahuaDriver("camera", "", "", ports=[80], client=client(fake))
    driver.first_account(GOOD)
    assert fake.users["admin"][0] == GOOD and driver.info()["serial"] == "TEST0002"
    with pytest.raises(SetupError, match="already"):
        driver.first_account(GOOD)


def test_dahua_reads_back_what_it_set():
    fake, driver = signed_in("dahua")
    driver.set_clock("time.example.net", "Europe/Paris")
    # This firmware ignored NTP.Address, so the list was used as well.
    assert fake.config["NTP.ServerList[0].Address"] == "time.example.net"
    assert fake.config["NTP.TimeZone"] == "1" and fake.config["Locales.DSTStart.Week"] == "-1"
    assert driver.enable_streams() and fake.config["RTSP.Enable"] == "true"
    assert driver.close_services() == "Turned off: cloud access, UPnP, Telnet."


def test_dahua_says_which_characters_it_cannot_take():
    fake, driver = signed_in("dahua")
    with pytest.raises(SetupError, match="without"):
        driver.set_password("Semi;colon1")
    assert fake.users["admin"][0] == "admin"


def test_axis_first_account_is_root_and_a_short_password_is_explained():
    fake = Axis()
    driver = AxisDriver("camera", "", "", ports=[80], client=client(fake))
    with pytest.raises(SetupError, match="15 characters"):
        driver.first_account("Short-pw-1")
    driver.first_account(GOOD)
    assert driver.username == "root" and fake.users["root"][0] == GOOD
    driver.add_viewer("viewer", GOOD)
    assert fake.set["onvif"]


def test_reolink_turns_on_its_streams_and_corrects_its_clock():
    fake, driver = signed_in("reolink")
    assert driver.enable_streams() == "Turned on: RTSP and ONVIF."
    assert driver.enable_streams() == ""
    driver.set_clock("time.example.net", "America/New_York")
    assert fake.clock["timeZone"] == 18000 and fake.dst["startMon"] == 3
    assert fake.set["ntp"]["server"] == "time.example.net"
    assert driver.close_services() == "Turned off: cloud access, UPnP."
    driver.close()
    assert not fake.token  # signed out: the camera keeps few sessions


def test_onvif_login_follows_a_clock_that_is_years_behind():
    fake, driver = signed_in("onvif")
    driver.info()
    driver.set_clock("", "America/New_York")
    assert fake.set["clock"] == ("Manual", "EST5EDT,M3.2.0,M11.1.0")
    driver.accounts()
    assert fake.refused == 0


def test_onvif_restarts_when_the_camera_asks_for_it():
    fake, driver = signed_in("onvif")
    driver.info()
    assert "restarts" in driver.set_address(Address(dhcp=True))
    assert fake.set["SystemReboot"] and fake.set["address"][2] == "true"


def test_onvif_explains_a_weak_password():
    fake, driver = signed_in("onvif")
    driver.info()
    with pytest.raises(SetupError, match="stronger"):
        driver.set_password("short1")
    assert driver.password == "123456"


def test_a_driver_that_cannot_says_so():
    _fake, driver = signed_in("onvif")
    with pytest.raises(NotOffered):
        driver.close_services()


def test_zone_helpers():
    assert posix_tz("America/New_York") == "EST5EDT,M3.2.0,M11.1.0"
    assert posix_tz("Not/AZone") == ""
    assert dst_rule("CET-1CEST,M3.5.0,M10.5.0/3") == {"start": (3, 5, 0, 2), "end": (10, 5, 0, 3)}
    assert dst_rule("IST-5:30") == {}
    assert utc_offset_minutes("America/New_York") == -300
    assert utc_offset_minutes("Asia/Kolkata") == 330
    assert zone_text("America/New_York").startswith("CST+5:00:00DST01:00:00,M3.2.0/02:00:00")
    assert zone_text("Asia/Kolkata") == "CST-5:30:00"
    assert mask(23) == "255.255.254.0" and hostname("Front Door, 2!") == "Front-Door-2"


def test_dahua_setup_state_reads_the_low_bits():
    assert setup_state(405) == "new" and setup_state(406) == "ready"
    assert setup_state(0) == "" and setup_state(None) == ""
