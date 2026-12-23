"""Which addresses one port scan takes (#1468). Pure; documentation addresses."""

import ipaddress
import random

import pytest

from app.attack_surface.utils import jobs
from app.attack_surface.utils.addresses import address_count
from app.attack_surface.utils.addresses import merged
from app.attack_surface.utils.addresses import spans_of
from app.attack_surface.utils.addresses import without
from app.attack_surface.utils.targets import choose
from app.attack_surface.utils.targets import resume
from app.attack_surface.utils.targets import size
from app.attack_surface.utils.targets import within

IP = ipaddress.ip_address


def spans(*ranges):
    return spans_of([ipaddress.ip_network(text) for text in ranges], 4)


def hosts(*values):
    return [IP(value) for value in values]


def held(found):
    """Every address a job would scan."""
    kept = without(spans(*[text for text in found.targets if "." in text]), spans(*found.exclude))
    return {IP(number) for first, last in kept for number in range(first, last + 1)} | {
        ipaddress.ip_network(text).network_address for text in found.targets if ":" in text
    }


def test_the_hosts_that_come_first_and_then_the_rest_of_the_ranges():
    ranges, known = spans("192.0.2.0/28"), hosts("198.51.100.7", "2001:db8::7", "192.0.2.3")
    holes = spans("192.0.2.5/32")
    silent = without(ranges, merged(holes + spans("192.0.2.3/32")))
    found = choose(known, silent, holes, room=100)
    assert found.targets == ["192.0.2.0/28", "198.51.100.7/32", "2001:db8::7/128"]
    assert found.exclude == ["192.0.2.5/32"]
    assert found.hosts == len(held(found)) == 17
    assert found.sweep.noted() == {"from": "192.0.2.0", "to": "192.0.2.15", "count": 14}


def test_only_as_many_as_there_is_room_for():
    silent = spans("192.0.2.0/24")
    first = hosts("198.51.100.1", "198.51.100.2", "198.51.100.3")
    assert held(choose(first, silent, [], room=2)) == set(first[:2])
    found = choose(first, silent, [], room=10)
    assert found.hosts == 10 and found.sweep.count == 7
    assert held(found) == {*first, *(IP("192.0.2.0") + at for at in range(7))}
    assert choose(first, silent, [], room=100, sweep_room=5).hosts == 8
    assert choose(first, silent, [], room=100, sweep_room=0).sweep is None
    assert choose([], [], [], room=100) is None
    assert choose([], silent, [], room=0) is None


def test_a_large_range_is_swept_in_turns():
    silent = without(spans("192.0.2.0/24"), spans("192.0.2.100/30"))
    seen, start = [], 0
    for _ in range(3):
        found = choose([], silent, spans("192.0.2.100/30"), room=100, start=start)
        seen.append(held(found))
        start = resume(found.sweep.noted(), silent)
    # 252 addresses: the third turn takes the last 52, and starts over with the first 48.
    assert [len(part) for part in seen] == [100, 100, 100]
    assert len(set.union(*seen)) == 252 and not seen[0] & seen[1]
    assert {IP("192.0.2.255"), IP("192.0.2.0"), IP("192.0.2.47")} <= seen[2] and IP("192.0.2.48") not in seen[2]
    assert found.sweep.noted() == {"from": "192.0.2.204", "to": "192.0.2.47", "count": 100}


def test_a_job_that_was_stopped_is_gone_on_from_where_it_got_to():
    silent = spans("192.0.2.0/24")

    def after(sweep, *covered):
        return str(IP(resume(sweep, silent, spans(*covered))))

    sweep = {"from": "192.0.2.10", "to": "192.0.2.200", "count": 191}
    assert resume(None, silent) == 0
    assert IP(resume(sweep, silent)) == IP("192.0.2.201")
    assert after(sweep) == "192.0.2.10"
    assert after(sweep, "192.0.2.0/25") == "192.0.2.128"
    assert after(sweep, "192.0.2.0/24") == "192.0.2.201"
    # Round the end. A job takes its addresses in order, so it got to the part after the turn first.
    wrapped = {"from": "192.0.2.200", "to": "192.0.2.50", "count": 107}
    assert after(wrapped, "192.0.2.0/26") == "192.0.2.200"
    assert after(wrapped, "192.0.2.0/27", "192.0.2.192/26") == "192.0.2.32"
    # The last address there is: the next sweep starts over.
    end = {"from": "255.255.255.0", "to": "255.255.255.255", "count": 256}
    assert choose([], silent, [], room=5, start=resume(end, silent)).sweep.first == int(IP("192.0.2.0"))


def test_the_runner_takes_no_range_wider_than_a_16():
    found = choose([], spans("10.0.0.0/15"), [], room=65536)
    assert found.targets == ["10.0.0.0/16"]
    wide = choose([IP("10.2.0.0")], spans("10.0.0.0/15"), [], room=65536, start=int(IP("10.0.128.0")))
    assert wide.hosts == 65536
    jobs.scan_job("weekly", wide.targets, wide.exclude)


def test_what_would_take_too_many_ranges_is_cut_to_what_fits():
    # Every other address is excluded: no job can name them all, whichever way it is written.
    holes = [(int(IP("10.0.0.0")) + at, int(IP("10.0.0.0")) + at) for at in range(0, 65536, 2)]
    silent = without(spans("10.0.0.0/16"), holes)
    found = choose(hosts("198.51.100.7"), silent, holes, room=65536)
    assert 2000 < found.hosts <= 8192
    body = jobs.scan_job("daily", found.targets, found.exclude)
    assert address_count(map(ipaddress.ip_network, body["targets"]), map(ipaddress.ip_network, body["exclude"]))[4] == found.hosts
    # The next one goes on from there.
    assert choose([], silent, holes, room=65536, start=resume(found.sweep.noted(), silent)).sweep.first > found.sweep.last


@pytest.mark.parametrize("seed", range(20))
def test_a_job_holds_exactly_what_was_chosen(seed):
    chance = random.Random(seed)
    ranges = merged([(base := chance.randrange(0, 4000), base + chance.randrange(0, 900)) for _ in range(chance.randrange(1, 6))])
    offset = int(IP("10.9.0.0"))
    ranges = [(first + offset, last + offset) for first, last in ranges]
    holes = merged([(at := offset + chance.randrange(0, 5000), at + chance.choice([0, 0, 3, 200])) for _ in range(chance.randrange(0, 30))])
    declared_holes = within(ranges, holes)
    open_to = without(ranges, holes)
    pool = [number for first, last in open_to for number in range(first, last + 1)]
    first = [IP(number) for number in chance.sample(pool, min(len(pool), chance.randrange(0, 40)))] + hosts("198.51.100.9")
    silent = without(open_to, merged([(int(host), int(host)) for host in first]))
    room = chance.randrange(1, 1500)
    found = choose(first, silent, declared_holes, room=room, start=offset + chance.randrange(0, 5000))
    chosen = held(found)
    assert found.hosts == len(chosen) == min(room, len(first) + size(silent))
    assert set(first[:room]) <= chosen
    assert not any(int(host) in {n for a, b in holes for n in range(a, b + 1)} for host in chosen)
    assert chosen <= {IP(number) for number in pool} | set(first)
    jobs.scan_job("daily", found.targets, found.exclude)
