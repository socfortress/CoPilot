import ipaddress
import random

import pytest

from runner import addresses
from runner import names
from runner.addresses import Plan
from runner.addresses import TargetProblem
from tests.support import DOCUMENTATION_NETWORKS

ALLOW = addresses.allowed_networks(DOCUMENTATION_NETWORKS)


def net(text):
    return ipaddress.ip_network(text, strict=False)


@pytest.mark.parametrize(
    "text",
    ["", " 192.0.2.1", "192.0.2.1 ", "fe80::1%eth0", "192.0.2.300", "example.com", "192.0.2.0/33", "1" * 65, None, 7],
)
def test_a_target_that_is_not_an_address_is_refused(text):
    with pytest.raises(TargetProblem) as problem:
        addresses.parse_network(text)
    assert problem.value.code == "not_an_address"


def test_host_bits_are_allowed_and_dropped():
    assert str(addresses.parse_network("192.0.2.77/24")) == "192.0.2.0/24"


def test_the_widest_ipv4_range_is_a_16():
    assert addresses.scan_target("198.51.0.0/16").prefixlen == 16
    with pytest.raises(TargetProblem) as problem:
        addresses.scan_target("198.50.0.0/15")
    assert problem.value.code == "too_wide"


def test_reverse_lookups_take_a_20_at_most():
    assert addresses.scan_target("198.51.96.0/20", min_ipv4_prefix=addresses.MIN_REVERSE_PREFIX).prefixlen == 20
    with pytest.raises(TargetProblem):
        addresses.scan_target("198.51.96.0/19", min_ipv4_prefix=addresses.MIN_REVERSE_PREFIX)


def test_ipv6_space_is_never_swept():
    assert addresses.scan_target("2001:db8::10").prefixlen == 128
    with pytest.raises(TargetProblem) as problem:
        addresses.scan_target("2001:db8::/64")
    assert problem.value.code == "ipv6_range"


@pytest.mark.parametrize(
    "text",
    [
        "10.0.0.1",
        "172.16.5.0/24",
        "192.168.1.1",
        "127.0.0.1",
        "100.64.0.1",
        "169.254.1.1",
        "0.0.0.0",
        "255.255.255.255",
        "224.0.0.1",
        "239.255.255.250",
        "192.0.2.1",
        "198.18.0.1",
        "::1",
        "fe80::1",
        "fc00::1",
        "ff02::1",
        "2001:db8::1",
        "64:ff9b::808:808",
        "64:ff9b:1::1",
        "2002:c000:0201::1",
        "2001::1",
        "::ffff:8.8.8.8",
        "::8.8.8.8",
    ],
)
def test_private_reserved_and_translated_addresses_are_never_public(text):
    assert not addresses.is_public(net(text))


@pytest.mark.parametrize("text", ["8.8.8.8", "1.1.1.0/24", "2606:4700:4700::1111", "9.9.9.9"])
def test_global_addresses_are_public(text):
    assert addresses.is_public(net(text))


@pytest.mark.parametrize("text", ["172.0.0.0/11", "192.0.0.0/16", "198.51.0.0/16", "203.0.0.0/16", "192.88.0.0/16", "100.0.0.0/9"])
def test_a_range_holding_a_reserved_block_is_not_public(text):
    # is_global judges a range by its first and last address: 192.0.0.0/16 passes it, though
    # it holds 192.0.0.0/24 and 192.0.2.0/24.
    assert not addresses.is_public(net(text))


def test_documentation_networks_are_public_only_when_a_test_says_so():
    assert not addresses.is_public(net("192.0.2.0/24"))
    assert addresses.is_public(net("192.0.2.0/24"), ALLOW)
    assert addresses.is_public(net("2001:db8::10"), ALLOW)
    # Only inside the allowed networks: a range that spills out is still judged normally.
    assert not addresses.is_public(net("192.0.0.0/16"), ALLOW)


def test_check_public_names_the_problem_not_the_address():
    with pytest.raises(TargetProblem) as problem:
        addresses.check_public(net("10.1.2.3"))
    assert problem.value.code == "not_public"
    assert "10.1.2.3" not in str(problem.value)


def test_a_plan_lists_each_address_once_in_order_without_the_excluded_ones():
    plan = Plan(
        [net("192.0.2.8/30"), net("192.0.2.10"), net("192.0.2.4/30"), net("2001:db8::2"), net("2001:db8::1")],
        [net("192.0.2.9"), net("192.0.2.0/30"), net("2001:db8::1")],
    )
    assert [str(a) for a in plan.addresses(4)] == [
        "192.0.2.4",
        "192.0.2.5",
        "192.0.2.6",
        "192.0.2.7",
        "192.0.2.8",
        "192.0.2.10",
        "192.0.2.11",
    ]
    assert [str(a) for a in plan.addresses(6)] == ["2001:db8::2"]
    assert plan.count(4) == 7
    assert plan.count(6) == 1
    assert plan.count() == 8
    assert plan.excluded == 2


def test_an_exclusion_of_another_family_or_outside_the_targets_removes_nothing():
    plan = Plan([net("192.0.2.0/29")], [net("2001:db8::/32"), net("198.51.100.0/24")])
    assert plan.count() == 8
    assert plan.excluded == 0


def test_a_plan_matches_a_set_of_addresses_however_its_ranges_overlap():
    rng = random.Random(1468)
    for _ in range(300):
        targets = [net(f"192.0.2.{rng.randrange(0, 256)}/{rng.choice([24, 26, 28, 30, 32])}") for _ in range(rng.randrange(1, 5))]
        holes = [net(f"192.0.2.{rng.randrange(0, 256)}/{rng.choice([25, 27, 29, 31, 32])}") for _ in range(rng.randrange(0, 5))]
        expected = sorted({a for t in targets for a in t} - {a for h in holes for a in h})
        plan = Plan(targets, holes)
        assert list(plan.addresses(4)) == expected
        assert plan.count(4) == len(expected)
        assert plan.excluded == len({a for t in targets for a in t}) - len(expected)


def test_chunks_hold_256_addresses_at_most():
    plan = Plan([net("198.51.100.0/24"), net("203.0.113.0/26"), net("203.0.113.100/30")])
    sizes = [len(chunk) for chunk in addresses.chunks(plan.addresses(4))]
    assert sizes == [256, 68]
    assert [len(chunk) for chunk in addresses.chunks(iter(range(10)), size=4)] == [4, 4, 2]


def test_a_chunk_is_named_by_the_fewest_ranges_that_hold_it():
    plan = Plan([net("198.51.100.0/24"), net("203.0.113.1/32"), net("203.0.113.2/31")])
    assert [addresses.ranges(chunk) for chunk in addresses.chunks(plan.addresses(4))] == [
        ["198.51.100.0/24"],
        ["203.0.113.1/32", "203.0.113.2/31"],
    ]
    assert addresses.ranges([ipaddress.ip_address("2001:db8::10"), ipaddress.ip_address("2001:db8::12")]) == [
        "2001:db8::10/128",
        "2001:db8::12/128",
    ]


def test_local_source_never_raises():
    value = addresses.local_source(ipaddress.ip_address("192.0.2.10"))
    assert value is None or ipaddress.ip_address(value)


@pytest.mark.parametrize(
    "value, expected",
    [
        ("Example.COM.", "example.com"),
        ("www.example.com", "www.example.com"),
        ("xn--bcher-kva.example", "xn--bcher-kva.example"),
        (" mail.example.com ", "mail.example.com"),
        ("*.example.com", None),
        ("_dmarc.example.com", None),
        ("localhost", None),
        ("example.123", None),
        ("-bad.example.com", None),
        ("bad-.example.com", None),
        ("a..example.com", None),
        ("exa mple.com", None),
        ("a" * 64 + ".example.com", None),
        # 253 characters is the most a name may have.
        (".".join(["abcdefghi"] * 25) + ".com", ".".join(["abcdefghi"] * 25) + ".com"),
        (".".join(["abcdefghi"] * 26) + ".com", None),
        (42, None),
        (None, None),
    ],
)
def test_names_are_held_to_one_shape(value, expected):
    assert names.normalize(value) == expected


def test_a_name_relates_to_its_parent_and_domain():
    assert names.parent("a.b.example.com") == "b.example.com"
    assert names.parent("www.example.com") == "example.com"
    assert names.parent("example.com") is None
    assert names.under("www.example.com", "example.com")
    assert names.under("example.com", "example.com")
    assert not names.under("badexample.com", "example.com")
