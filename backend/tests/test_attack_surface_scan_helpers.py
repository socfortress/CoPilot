"""The scan's pure helpers (#1468): windows, port lists and vendors' platforms."""

from datetime import datetime
from datetime import timedelta

import pytest

from app.attack_surface.services.settings import default_windows
from app.attack_surface.utils.platforms import PLATFORMS
from app.attack_surface.utils.platforms import platform_of
from app.attack_surface.utils.ports import ALL_PORTS
from app.attack_surface.utils.ports import PortSet
from app.attack_surface.utils.windows import DAILY
from app.attack_surface.utils.windows import WEEKLY
from app.attack_surface.utils.windows import next_window
from app.attack_surface.utils.windows import open_window


def windows(zone="UTC", daily=("01:00", 6), weekly=(4, "22:00", 48)):
    weekday, start, hours = weekly
    return {
        "timezone": zone,
        "daily": {"start": daily[0], "hours": daily[1]},
        "weekly": {"weekday": weekday, "start": start, "hours": hours},
    }


def at(text):
    return datetime.fromisoformat(text)


def test_a_daily_window_opens_and_closes_by_the_customers_clock():
    rome = windows("Europe/Rome")  # UTC+1 in December
    opens, closes = at("2026-12-21T00:00"), at("2026-12-21T06:00")
    assert open_window(rome, DAILY, opens - timedelta(seconds=1)) is None
    assert open_window(rome, DAILY, opens) == (opens, closes)
    assert open_window(rome, DAILY, closes - timedelta(seconds=1)) == (opens, closes)
    assert open_window(rome, DAILY, closes) is None
    assert next_window(rome, DAILY, opens) == (at("2026-12-22T00:00"), at("2026-12-22T06:00"))


def test_a_daily_window_that_started_yesterday_is_still_open():
    late = windows("America/New_York", daily=("20:00", 10))
    assert open_window(late, DAILY, at("2026-12-22T10:30")) == (at("2026-12-22T01:00"), at("2026-12-22T11:00"))


def test_a_window_of_a_whole_day_is_always_open_and_each_day_is_its_own():
    always = windows(daily=("06:00", 24))
    before, after = open_window(always, DAILY, at("2026-12-21T05:59")), open_window(always, DAILY, at("2026-12-21T06:00"))
    assert before.end == after.start == at("2026-12-21T06:00")


@pytest.mark.parametrize(
    "zone, day, hours",
    [
        ("Europe/Rome", "2026-03-29", 5),  # the clocks go forward at 02:00
        ("Europe/Rome", "2026-10-25", 7),  # and back at 03:00
        ("America/New_York", "2026-03-08", 5),
        ("Asia/Kolkata", "2026-03-29", 6),
    ],
)
def test_a_window_ends_when_the_clock_says_so_even_when_it_changes(zone, day, hours):
    noon = at(f"{day}T12:00")
    window = next(w for w in (next_window(windows(zone), DAILY, noon - timedelta(days=1)),) if w)
    assert window.end - window.start == timedelta(hours=hours)


def test_a_window_the_clocks_skip_does_not_exist():
    skipped = windows("Europe/Rome", daily=("02:00", 1))
    assert next_window(skipped, DAILY, at("2026-03-28T12:00")).start == at("2026-03-30T00:00")
    assert open_window(skipped, DAILY, at("2026-03-29T01:00")) is None


def test_the_weekly_window_runs_over_the_weekend():
    berlin = windows("Europe/Berlin")
    friday, sunday = at("2026-12-18T21:00"), at("2026-12-20T21:00")
    assert open_window(berlin, WEEKLY, friday - timedelta(seconds=1)) is None
    for moment in (friday, at("2026-12-19T12:00"), sunday - timedelta(seconds=1)):
        assert open_window(berlin, WEEKLY, moment) == (friday, sunday)
    assert open_window(berlin, WEEKLY, sunday) is None
    assert next_window(berlin, WEEKLY, sunday).start == at("2026-12-25T21:00")
    # On the day itself, before it starts, this week's is the next.
    assert next_window(berlin, WEEKLY, at("2026-12-25T08:00")).start == at("2026-12-25T21:00")


def test_the_default_windows_can_be_read():
    settings = default_windows("Pacific/Auckland")
    assert next_window(settings, DAILY, at("2026-12-21T00:00")).start == at("2026-12-21T12:00")
    assert next_window(settings, WEEKLY, at("2026-12-21T00:00")).start == at("2026-12-25T09:00")


def test_a_port_list_is_read_as_nmap_writes_it():
    ports = PortSet("1,3-4,22,8000-8010")
    assert [port for port in (1, 2, 3, 4, 5, 22, 7999, 8000, 8010, 8011) if port in ports] == [1, 3, 4, 22, 8000, 8010]
    udp = PortSet("U:53,123,161")
    assert 53 in udp and 123 in udp and 54 not in udp
    assert 1 in ALL_PORTS and 65535 in ALL_PORTS and 0 not in ALL_PORTS


@pytest.mark.parametrize("spec", [None, "", 80, "http", "5-3", "-1", "70000", ","])
def test_a_port_list_that_cannot_be_read_covers_nothing(spec):
    assert not any(port in PortSet(spec) for port in (0, 1, 3, 4, 5, 80, 443, 65535))
    assert 80 in PortSet(f"{spec},80")


def test_a_name_on_a_vendors_platform_is_told_by_its_cname_chain():
    assert platform_of(["shop.example.com", "example.myshopify.com"]) == "shopify"
    assert platform_of(["www.example.com", "edge.example.net", "site.azurewebsites.net"]) == "azure"
    assert platform_of(["contoso.sharepoint.com"]) == "microsoft"
    for bucket in ("example.s3.amazonaws.com", "example.s3.eu-west-1.amazonaws.com", "example.s3-website-eu-west-1.amazonaws.com"):
        assert platform_of([bucket]) == "aws", bucket
    assert platform_of(["abc123.execute-api.us-east-1.amazonaws.com"]) == "aws"


def test_the_customers_own_hosts_in_a_cloud_are_no_platform():
    own = ("vm.westeurope.cloudapp.azure.com", "s3-proxy-1.eu-west-1.elb.amazonaws.com", "ec2-198-51-100-7.compute-1.amazonaws.com")
    for name in own + ("www.example.com", "notgithub.io", "github.io"):
        assert platform_of([name]) is None, name


def test_every_platform_is_a_lower_case_name_a_chain_can_end_with():
    for suffix in PLATFORMS:
        assert suffix == suffix.lower().strip(".") and "." in suffix
        assert platform_of([f"tenant.{suffix}"]) == PLATFORMS[suffix]
