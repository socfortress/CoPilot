"""What a customer's attack surface may hold, and the runner's job bodies (#1468).

Pinned here: only public space is ever a seed (a range is judged by every address in it, not by its
ends); seed ranges are no wider than a /16 or a /48 and stored in one canonical form; exclusions take
any address or range; seed domains pass Customer Knowledge's checks and the runner's name shape, and
are never an internal network's; an exclusion takes any name; overlaps between customers are found as
a plain comparison would find them; a refusal never echoes the input; the job builders stay inside the
runner's limits. The runner itself is compared in ``test_attack_surface_runner_contract.py``.
"""

import ipaddress
import itertools
import random

import pytest

from app.attack_surface.utils import addresses
from app.attack_surface.utils import jobs
from app.attack_surface.utils import names
from app.attack_surface.utils.addresses import AddressProblem
from app.customer_knowledge.services.domains import DomainProblem

# --- Addresses ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "public"),
    [
        ("8.8.8.8", True),
        ("1.1.1.0/24", True),
        ("2606:4700::/32", True),
        ("2a00:1450:4009:81f::200e", True),
        ("10.1.2.3", False),
        ("172.16.0.0/12", False),
        ("192.168.1.0/24", False),
        ("100.64.0.1", False),
        ("127.0.0.1", False),
        ("169.254.169.254", False),
        ("0.0.0.0/8", False),
        ("224.0.0.1", False),
        ("255.255.255.255", False),
        ("192.0.2.10", False),
        ("198.51.100.0/24", False),
        ("203.0.113.5", False),
        ("198.18.0.1", False),
        # Python calls these global by their ends; each reaches into a reserved block.
        ("192.0.0.0/16", False),
        ("198.0.0.0/8", False),
        ("172.0.0.0/8", False),
        ("::1", False),
        ("::ffff:8.8.8.8", False),
        ("64:ff9b::808:808", False),
        ("2002:808:808::1", False),
        ("2001:db8::1", False),
        ("2001::1", False),
        ("fd00::1", False),
        ("fe80::1", False),
        ("ff02::1", False),
    ],
)
def test_only_public_space_is_public(text, public):
    assert addresses.is_public(addresses.parse_network(text)) is public


@pytest.mark.parametrize(
    ("text", "stored"),
    [
        ("8.8.8.8", "8.8.8.8/32"),
        (" 1.1.1.7/24 ", "1.1.1.0/24"),
        ("8.8.0.0/16", "8.8.0.0/16"),
        ("2606:4700:0:0::/48", "2606:4700::/48"),
        ("2606:4700::1", "2606:4700::1/128"),
        ("2A00:1450:4009:81F::200E", "2a00:1450:4009:81f::200e/128"),
    ],
)
def test_a_seed_range_is_stored_in_one_canonical_form(text, stored):
    assert addresses.checked_seed_range(text) == stored


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("", addresses.BAD_RANGE),
        ("   ", addresses.BAD_RANGE),
        (None, addresses.BAD_RANGE),
        (167772161, addresses.BAD_RANGE),
        ("8.8.8", addresses.BAD_RANGE),
        ("8.8.8.8/33", addresses.BAD_RANGE),
        ("8.8.8.8 /24", addresses.BAD_RANGE),
        ("fe80::1%eth0", addresses.BAD_RANGE),
        ("example.com", addresses.BAD_RANGE),
        ("1" * 65, addresses.BAD_RANGE),
        ("10.0.0.0/24", addresses.NOT_PUBLIC),
        ("192.0.0.0/16", addresses.NOT_PUBLIC),
        ("0.0.0.0/0", addresses.NOT_PUBLIC),
        ("::/0", addresses.NOT_PUBLIC),
        ("8.0.0.0/15", addresses.TOO_WIDE),
        ("8.0.0.0/8", addresses.TOO_WIDE),
        ("2606:4700::/47", addresses.TOO_WIDE),
    ],
)
def test_a_refused_seed_range_says_why_without_echoing_it(text, problem):
    with pytest.raises(AddressProblem) as refusal:
        addresses.checked_seed_range(text)
    assert str(refusal.value) == problem
    assert str(text) not in str(refusal.value) or not str(text).strip()


@pytest.mark.parametrize(
    ("text", "stored"),
    [("10.0.0.0/8", "10.0.0.0/8"), ("8.8.8.8", "8.8.8.8/32"), ("0.0.0.0/0", "0.0.0.0/0"), ("2606:4700::/32", "2606:4700::/32")],
)
def test_an_exclusion_takes_any_address_or_range(text, stored):
    assert addresses.checked_exclusion(text) == stored


def test_an_exclusion_must_still_be_an_address():
    with pytest.raises(AddressProblem):
        addresses.checked_exclusion("not an address")


def test_overlapping_ranges_are_found_as_a_plain_comparison_finds_them():
    net = ipaddress.ip_network
    others = [net("8.8.8.0/24"), net("8.8.9.0/24"), net("1.1.1.1/32"), net("2606:4700::/48")]
    claims = [net("8.8.8.8/32"), net("8.8.0.0/16"), net("8.8.10.0/24"), net("1.1.1.0/31"), net("2606:4700::1/128"), net("2606:4701::/48")]
    assert addresses.overlapping(claims, others) == [True, True, False, True, True, False]
    assert addresses.overlapping(claims, []) == [False] * len(claims)
    assert addresses.overlapping([], others) == []

    rng = random.Random(1468)

    def some_networks(count):
        found = []
        for _ in range(count):
            # A small corner of each family, so ranges meet often.
            base, top, width = rng.choice(
                ((int(ipaddress.ip_address("8.8.0.0")), 32, 10), (int(ipaddress.ip_address("2606:4700::")), 128, 10)),
            )
            address = ipaddress.ip_address(base + rng.randrange(1 << width))
            found.append(net(f"{address}/{rng.randint(top - width, top)}", strict=False))
        return found

    for _ in range(300):
        claims, others = some_networks(rng.randint(0, 6)), some_networks(rng.randint(0, 6))
        plain = [any(claim.version == other.version and claim.overlaps(other) for other in others) for claim in claims]
        assert addresses.overlapping(claims, others) == plain, (claims, others)


def test_ipv6_ranges_attribute_addresses_and_only_single_ipv6_addresses_are_scanned():
    assert addresses.is_scan_target(ipaddress.ip_network("203.0.113.0/24"))
    assert addresses.is_scan_target(ipaddress.ip_network("2001:db8::1/128"))
    assert not addresses.is_scan_target(ipaddress.ip_network("2001:db8::/48"))
    # Every address here is documentation space, the neighbours just outside each range included.
    ranges = addresses.AddressSet(ipaddress.ip_network(text) for text in ("2001:db8:1::/48", "203.0.113.64/27", "203.0.113.96/27"))
    inside = (
        "2001:db8:1::",
        "2001:db8:1::1111",
        "2001:db8:1:ffff:ffff:ffff:ffff:ffff",
        "203.0.113.64",
        "203.0.113.95",
        "203.0.113.96",
        "203.0.113.127",
    )
    outside = ("2001:db8:0:ffff:ffff:ffff:ffff:ffff", "2001:db8:2::", "203.0.113.63", "203.0.113.128", "198.51.100.8", "0.0.0.0", "::")
    assert all(ipaddress.ip_address(text) in ranges for text in inside)
    assert not any(ipaddress.ip_address(text) in ranges for text in outside)
    assert ipaddress.ip_address("203.0.113.8") not in addresses.AddressSet()


def test_spans_are_written_as_the_fewest_ranges_that_hold_exactly_them():
    spans = addresses.spans_of([ipaddress.ip_network(text) for text in ("203.0.113.0/25", "203.0.113.128/25", "198.51.100.7/32")], 4)
    assert addresses.networks_of(spans, 4) == ["198.51.100.7/32", "203.0.113.0/24"]
    first, last = (int(ipaddress.ip_address(text)) for text in ("192.0.2.1", "192.0.2.4"))
    assert addresses.networks_of([(first, last)], 4) == ["192.0.2.1/32", "192.0.2.2/31", "192.0.2.4/32"]
    assert addresses.networks_of(addresses.spans_of([ipaddress.ip_network("2001:db8::1/128")], 6), 6) == ["2001:db8::1/128"]


def test_addresses_are_counted_once_by_version_without_the_excluded_ones():
    net = ipaddress.ip_network
    assert addresses.address_count([]) == {4: 0, 6: 0}
    assert addresses.address_count([net("203.0.113.0/24"), net("203.0.113.0/25"), net("203.0.113.8/32")]) == {4: 256, 6: 0}
    assert addresses.address_count([net("203.0.113.0/25"), net("203.0.113.128/25"), net("198.51.100.0/24")]) == {4: 512, 6: 0}
    excluded = [net("203.0.113.0/26"), net("203.0.113.200/32"), net("192.0.2.0/24"), net("2001:db8::2/128")]
    assert addresses.address_count([net("203.0.113.0/24"), net("2001:db8::1/128")], excluded) == {4: 191, 6: 1}
    assert addresses.address_count([net("198.51.100.0/24"), net("203.0.113.0/24")], [net("0.0.0.0/0")]) == {4: 0, 6: 0}
    # One exclusion may span several targets, and several exclusions one target.
    holes = [net("198.51.100.128/25"), net("203.0.113.0/30"), net("203.0.113.4/30"), net("203.0.113.255/32")]
    assert addresses.address_count([net("198.51.100.0/24"), net("203.0.113.0/24")], holes) == {4: 128 + 247, 6: 0}


# --- Names ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "stored"),
    [
        ("example.com", "example.com"),
        (" Example.COM. ", "example.com"),
        ("shop.example.co.uk", "shop.example.co.uk"),
        ("bücher.com", "xn--bcher-kva.com"),
        ("example.github.io", "example.github.io"),
    ],
)
def test_a_seed_domain_is_stored_as_the_runner_reads_it(text, stored):
    assert names.checked_seed_domain(text) == stored
    assert names.normalize(stored) == stored


@pytest.mark.parametrize(
    "text",
    [
        "",
        "example",
        "*.example.com",
        "_dmarc.example.com",
        "example.com/path",
        "https://example.com",
        "8.8.8.8",
        "example.c0m",
        "example.c",
        "co.uk",
        "github.io",
        "gmail.com",
        None,
    ],
)
def test_a_seed_domain_that_isnt_one_is_refused(text):
    with pytest.raises(DomainProblem):
        names.checked_seed_domain(text)


@pytest.mark.parametrize("text", ["corp.local", "dc01.CORP.lan", "intranet.test", "www.example", "host.home.arpa.", "db.internal"])
def test_an_internal_network_s_name_is_never_a_seed(text):
    with pytest.raises(DomainProblem) as refusal:
        names.checked_seed_domain(text)
    assert str(refusal.value) == names.INTERNAL_NAME


@pytest.mark.parametrize(
    ("text", "stored"),
    [
        ("www.example.com", "www.example.com"),
        (" VPN.Example.com. ", "vpn.example.com"),
        ("bücher.com", "xn--bcher-kva.com"),
        # It only takes names away, so what can't be a customer's domain can still be excluded.
        ("co.uk", "co.uk"),
        ("gmail.com", "gmail.com"),
        ("dc01.corp.local", "dc01.corp.local"),
    ],
)
def test_an_exclusion_takes_any_name(text, stored):
    assert names.checked_exclusion_name(text) == stored
    assert names.normalize(stored) == stored


@pytest.mark.parametrize(
    "text",
    ["", "   ", ".", "example", "*.example.com", "_dmarc.example.com", "example.com/path", "8.8.8.8", "a..b.com", None, 42],
)
def test_an_exclusion_must_still_be_a_name(text):
    with pytest.raises(DomainProblem) as refusal:
        names.checked_exclusion_name(text)
    assert str(refusal.value) == names.BAD_DOMAIN


def test_overlapping_names_are_found_as_a_plain_comparison_finds_them():
    others = [("example.com", True), ("www.example.org", False), ("shop.example.net", True)]
    claims = [
        ("example.com", True),
        ("vpn.example.com", False),
        ("example.org", True),  # holds another's www
        ("example.org", False),
        ("www.example.org", False),
        ("mail.example.org", True),
        ("example.net", False),
        ("a.shop.example.net", True),
        ("notexample.com", True),
    ]
    assert names.overlapping(claims, others) == [True, True, True, False, True, False, False, True, False]
    assert names.overlapping(claims, []) == [False] * len(claims)
    assert names.overlapping([], others) == []

    every_name = [".".join(labels) for depth in range(1, 5) for labels in itertools.product("ab", repeat=depth)]
    rng = random.Random(1468)

    def some_claims(count):
        return [(rng.choice(every_name), rng.random() < 0.5) for _ in range(count)]

    def claimed(claim):
        name, whole = claim
        return {other for other in every_name if names.under(other, name)} if whole else {name}

    for _ in range(500):
        claims, others = some_claims(rng.randint(0, 4)), some_claims(rng.randint(0, 4))
        plain = [any(claimed(claim) & claimed(other) for other in others) for claim in claims]
        assert names.overlapping(claims, others) == plain, (claims, others)


def test_names_relate_by_their_labels():
    assert names.under("www.example.com", "example.com")
    assert names.under("example.com", "example.com")
    assert not names.under("notexample.com", "example.com")
    assert names.normalize("WWW.Example.com.") == "www.example.com"
    assert names.normalize("a" * 64 + ".com") is None
    assert names.normalize("example.com\n.") is None


# --- Job bodies -----------------------------------------------------------------------------------


def test_a_scan_body_leaves_out_what_the_runner_defaults():
    assert jobs.scan_job("weekly", ["203.0.113.0/24", "203.0.113.0/24"]) == {
        "kind": "scan",
        "profile": "weekly",
        "targets": ["203.0.113.0/24"],
    }
    body = jobs.scan_job(
        "daily",
        ["203.0.113.0/24"],
        ["203.0.113.8/32"],
        [8834, 22, 22],
        timeout_seconds=3600,
        max_rate=100,
        ssl_enum_ciphers=True,
    )
    assert body == {
        "kind": "scan",
        "profile": "daily",
        "targets": ["203.0.113.0/24"],
        "exclude": ["203.0.113.8/32"],
        "extra_ports": [22, 8834],
        "options": {"timeout_seconds": 3600, "max_rate": 100, "ssl_enum_ciphers": True},
    }


@pytest.mark.parametrize(
    "call",
    [
        lambda: jobs.scan_job("hourly", ["203.0.113.8/32"]),
        lambda: jobs.scan_job("daily", []),
        lambda: jobs.scan_job("daily", [f"10.0.{n // 256}.{n % 256}/32" for n in range(jobs.MAX_SCAN_TARGETS + 1)]),
        lambda: jobs.scan_job("weekly", ["203.0.113.8/32"], extra_ports=[8834]),
        lambda: jobs.scan_job("daily", ["203.0.113.8/32"], extra_ports=[0]),
        lambda: jobs.scan_job("daily", ["203.0.113.8/32"], extra_ports=[True]),
        lambda: jobs.scan_job("daily", ["203.0.113.8/32"], extra_ports=range(1, jobs.MAX_EXTRA_PORTS + 2)),
        lambda: jobs.scan_job("daily", ["203.0.113.8/32"], timeout_seconds=299),
        lambda: jobs.scan_job("daily", ["203.0.113.8/32"], max_rate=0),
        lambda: jobs.discover_job(),
        lambda: jobs.discover_job(domains=[f"d{n}.example" for n in range(jobs.MAX_DOMAINS + 1)]),
        lambda: jobs.discover_job(domains=["example.com"], sources=["shodanct"]),
        lambda: jobs.discover_job(domains=["example.com"], max_names=0),
        lambda: jobs.probe_job([]),
        lambda: jobs.probe_job([("www.example.com", [])]),
        lambda: jobs.probe_job([("www.example.com", [f"203.0.113.{n}" for n in range(jobs.MAX_PROBE_ADDRESSES + 1)])]),
        lambda: jobs.probe_job([("www.example.com", ["203.0.113.8"])], http_ports=[], tls_ports=[]),
    ],
)
def test_a_body_past_the_runners_limits_is_a_bug_in_the_caller(call):
    with pytest.raises(ValueError):
        call()


@pytest.mark.parametrize(
    "call",
    [
        # Addresses and ranges in canonical form only, as CoPilot stores them.
        lambda: jobs.scan_job("daily", ["203.0.113.7/24"]),
        lambda: jobs.scan_job("daily", ["203.0.113.8"]),
        lambda: jobs.scan_job("daily", ["2001:DB8::1/128"]),
        lambda: jobs.scan_job("daily", [" 203.0.113.8/32"]),
        lambda: jobs.scan_job("daily", ["203.0.113.0/24"], ["203.0.113.8"]),
        lambda: jobs.scan_job("daily", [None]),
        # A target no wider than a /16, and IPv6 one address at a time.
        lambda: jobs.scan_job("weekly", ["10.0.0.0/15"]),
        lambda: jobs.scan_job("weekly", ["2001:db8::/120"]),
        # At most 65,536 IPv4 addresses, and something left after the exclusions.
        lambda: jobs.scan_job("weekly", ["10.0.0.0/16", "10.1.0.0/16"]),
        lambda: jobs.scan_job("daily", ["203.0.113.0/24"], ["203.0.113.0/25", "203.0.113.128/25"]),
        # Names in the runner's form.
        lambda: jobs.discover_job(domains=["Example.com"]),
        lambda: jobs.discover_job(names=["*.example.com"]),
        lambda: jobs.discover_job(names=["vpn.example.com."]),
        lambda: jobs.discover_job(names=["_sip._tcp.example.com"]),
        lambda: jobs.probe_job([("WWW.example.com", ["203.0.113.8"])]),
        # Reverse lookups: IPv4 ranges no wider than a /20, one IPv6 address, 4,096 addresses at most.
        lambda: jobs.discover_job(reverse=["10.0.0.0/19"]),
        lambda: jobs.discover_job(reverse=["2001:db8::/120"]),
        lambda: jobs.discover_job(reverse=["10.0.0.0/20", "10.0.16.0/20"]),
        lambda: jobs.discover_job(reverse=["10.0.0.0/20", "2001:db8::1/128"]),
        # A probed address is one address, in canonical form.
        lambda: jobs.probe_job([("www.example.com", ["203.0.113.8/32"])]),
        lambda: jobs.probe_job([("www.example.com", ["2001:DB8::1"])]),
    ],
)
def test_a_body_outside_the_runners_rules_is_a_bug_in_the_caller(call):
    with pytest.raises(ValueError):
        call()


def test_a_scan_counts_its_addresses_after_the_exclusions():
    assert jobs.scan_job("weekly", ["10.0.0.0/16", "10.1.0.0/16"], ["10.1.0.0/16"])["targets"] == ["10.0.0.0/16", "10.1.0.0/16"]
    assert jobs.scan_job("daily", ["2001:db8::1/128", "203.0.113.0/24"], ["203.0.113.0/24"])["exclude"] == ["203.0.113.0/24"]
    # Overlapping lookups count once; both IP versions count together.
    assert jobs.discover_job(reverse=["10.0.0.0/20", "10.0.8.0/21"])["reverse"] == ["10.0.0.0/20", "10.0.8.0/21"]
    assert jobs.discover_job(reverse=["10.0.8.0/21", "2001:db8::1/128"])["reverse"] == ["10.0.8.0/21", "2001:db8::1/128"]


def test_discovery_and_probe_bodies():
    assert jobs.discover_job(domains=["example.com"], sources=["crtsh", "thc"], max_names=500, timeout_seconds=600) == {
        "kind": "discover",
        "domains": ["example.com"],
        "options": {"timeout_seconds": 600, "sources": ["crtsh", "thc"], "max_names": 500},
    }
    assert jobs.discover_job(names=["vpn.example.com"], reverse=["203.0.113.0/24"]) == {
        "kind": "discover",
        "names": ["vpn.example.com"],
        "reverse": ["203.0.113.0/24"],
    }
    assert jobs.probe_job([("www.example.com", ["203.0.113.8", "203.0.113.8"])], http_ports=[443, 80, 80]) == {
        "kind": "probe",
        "targets": [{"name": "www.example.com", "addresses": ["203.0.113.8"]}],
        "http_ports": [80, 443],
        "tls_ports": [443],
    }
