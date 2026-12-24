"""CoPilot can stop at any moment (#1468): while it hands a job over, follows it, or is halfway through storing
its results. Here it does, after every single commit of a night on which a lot happens, and what is stored in
the end has to be what an undisturbed night stores, and what the SOC is told of it what that one tells.
"""

from collections import Counter
from datetime import datetime

import pytest

from app.attack_surface.utils import runs
from tests.attack_surface_runner import Cert
from tests.attack_surface_runner import Net
from tests.attack_surface_runner import https
from tests.attack_surface_runner import port
from tests.attack_surface_runner import ssh
from tests.attack_surface_scan_support import run_scans

CERT = Cert(("www.example.com", "example.com"))
#: The stops are divided between this many tests.
PARTS = 4


def before() -> Net:
    net = Net()
    net.name("example.com", "198.51.100.20")
    net.name("www.example.com", "198.51.100.20", listed=["crtsh"])
    net.name("old.example.com", "198.51.100.40", listed=["crtsh"])
    net.name("moves.example.com", "198.51.100.50", listed=["crtsh"])
    net.host("198.51.100.20", {443: https(CERT)})
    net.site("www.example.com", "198.51.100.20", CERT)
    net.host("198.51.100.40", {22: ssh()})
    net.host("198.51.100.50", {22: ssh(), 5432: port("postgresql")})
    net.host("192.0.2.10", {22: ssh(), 3389: port("ms-wbt-server"), 8080: port("http", product="Jetty"), 445: port("microsoft-ds")})
    net.host("192.0.2.11", {443: https(CERT, product="FortiGate")})
    net.host("192.0.2.12", {21: port("ftp")})
    return net


def the_night_before(net: Net) -> None:
    """The first miss of what is gone tonight."""
    del net.names["old.example.com"], net.hosts["192.0.2.11"], net.hosts["192.0.2.10"].tcp[3389]


def tonight(net: Net) -> None:
    """Something of everything: new, changed, missed once, gone, and back."""
    found = Cert(("new.example.com", "www.example.org"), addresses=("203.0.113.77",))
    renewed = Cert(CERT.names, expires=datetime(2028, 1, 1), serial=2)
    net.name("new.example.com", "198.51.100.60")
    net.name("moves.example.com", "198.51.100.51")
    net.host("198.51.100.51", {5432: port("postgresql")})
    net.host("198.51.100.60", {6379: port("redis")})
    net.host("192.0.2.13", {443: https(found), 3306: port("mysql")})
    net.host("198.51.100.20", {443: https(renewed)})
    net.site("www.example.com", "198.51.100.20", renewed)
    net.hosts["192.0.2.10"].tcp[22] = ssh("9.9p2", "two")
    del net.hosts["192.0.2.10"].tcp[8080]
    net.ptr["192.0.2.10"] = ["mail.example.com"]


async def _stored(sky, jobs) -> tuple:
    """What a night left: the inventory, with the stage of the job that saw it for each of its times, the
    journal, and the notifications."""
    stages = {job.started_at: job.request["plan"]["stage"] for job in jobs}

    def plain(value):
        if isinstance(value, dict):
            return {key: plain(entry) for key, entry in value.items()}
        return stages.get(value, value) if isinstance(value, datetime) else value

    told = [(event.trigger.value, event.summary) for event in await sky.told()]
    return plain(await sky.inventory()), Counter(event[:3] for event in await sky.events(news=False)), told


@pytest.mark.parametrize("part", range(PARTS))
def test_a_night_ends_the_same_wherever_copilot_stops(monkeypatch, part):
    async def scenario(sky):
        await sky.customer("example.com", "192.0.2.0/28")
        for _ in range(2):
            await sky.night()
        the_night_before(sky.net)
        await sky.night()
        tonight(sky.net)
        evening = await sky.saved()
        with sky.stopping() as stops:
            jobs = await sky.night()
        inventory, journal, news = await _stored(sky, jobs)
        assert [job.request["plan"]["stage"] for job in jobs] == ["discover", "scan", "names", "probe"]
        assert {job.status for job in jobs} == {"completed"} and len(journal) > 30
        assert [trigger for trigger, _ in news] == ["attack_surface_new_services", "attack_surface_new_exposures"]

        for stop in stops[part::PARTS]:
            await sky.back_to(evening)
            with sky.stopping(stop):
                jobs = await sky.night()
            assert not [job for job in await sky.jobs() if job.status in runs.ACTIVE], stop
            stored, written, told = await _stored(sky, jobs)
            failed = [job.error_code for job in jobs if job.status != "completed"]
            if not failed:
                assert (stored, written, told) == (inventory, journal, news), stop
            else:
                # It stopped while it handed a job over. The others go on, and nothing is taken for gone.
                assert failed == ["dispatch_lost"] and len(jobs) == 4 and not written - journal, stop
                assert len({trigger for trigger, _ in told}) == len(told), stop

    run_scans(scenario, monkeypatch, before())
