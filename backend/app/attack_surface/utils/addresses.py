"""Which addresses and ranges a customer's attack surface may hold (#1468).

The public-space rule is the runner's (``easm-runner/runner/addresses.py``), so a range CoPilot
accepts never becomes a job the runner refuses: ``tests/test_attack_surface_runner_contract.py``
imports the runner's module and compares the two. Change both together.

- **Public only.** An address or range is public when Python calls it global and it reaches into
  none of ``NEVER_PUBLIC``. ``is_global`` judges a range by its first and last address, so it calls
  192.0.0.0/16 public though that holds two reserved /24s.
- **A seed range** is at most a /16 for IPv4 or a /48 for IPv6. An IPv4 range is scanned as it is
  (the runner takes up to a /16). An IPv6 range is never swept, since it can't be: it only says
  which of the addresses a customer's names resolve to are the customer's, and those are scanned
  one by one.
- **An exclusion** is any address or range: it only takes addresses away.

Every refusal is a fixed text that never echoes the input.
"""

import ipaddress
from bisect import bisect_right
from typing import Dict
from typing import Iterable
from typing import List
from typing import Sequence
from typing import Tuple
from typing import Union

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]
#: The first and the last address of a run of them, as integers.
Span = Tuple[int, int]

#: Blocks no public range may reach into: IANA's special-purpose blocks that aren't globally
#: reachable, and those ``is_global`` calls public on some Python versions (multicast, and NAT64,
#: 6to4, Teredo, IPv4-compatible or -mapped, which stand for another address). The runner's list.
NEVER_PUBLIC = tuple(
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.88.99.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "::/8",
        "64:ff9b::/96",
        "64:ff9b:1::/48",
        "100::/64",
        "2001::/23",
        "2001:db8::/32",
        "2002::/16",
        "3fff::/20",
        "5f00::/16",
        "fc00::/7",
        "fe80::/10",
        "fec0::/10",
        "ff00::/8",
    )
)

#: The widest seed range, by IP version.
WIDEST_SEED_PREFIX = {4: 16, 6: 48}
#: The longest text read as an address or a range (the runner's limit).
MAX_TEXT = 64

BAD_RANGE = "enter an IP address, or a range as an address, a slash and a prefix length"
NOT_PUBLIC = "this isn't public internet space: private, shared, reserved and documentation addresses are never scanned"
TOO_WIDE = "a range may be at most a /16 for IPv4 or a /48 for IPv6: enter the customer's own blocks"


class AddressProblem(ValueError):
    """An address or range CoPilot won't record. Its text is one of the fixed texts above."""


def parse_network(value: object) -> Network:
    """``value`` as an address or a range in CIDR notation, surrounding spaces ignored and host bits
    allowed (``.7/24`` names its /24). No IPv6 scope id. Raises ``AddressProblem``."""
    if not isinstance(value, str):
        raise AddressProblem(BAD_RANGE)
    text = value.strip()
    if not text or len(text) > MAX_TEXT or "%" in text:
        raise AddressProblem(BAD_RANGE)
    try:
        return ipaddress.ip_network(text, strict=False)
    except ValueError:
        raise AddressProblem(BAD_RANGE) from None


def is_public(network: Network) -> bool:
    """True when every address of ``network`` is public internet space."""
    return network.is_global and not any(network.version == other.version and network.overlaps(other) for other in NEVER_PUBLIC)


def checked_seed_range(value: object) -> str:
    """A seed range as stored: public, no wider than ``WIDEST_SEED_PREFIX``, in canonical form (one
    address as a /32 or /128). Raises ``AddressProblem``."""
    network = parse_network(value)
    if not is_public(network):
        raise AddressProblem(NOT_PUBLIC)
    if network.prefixlen < WIDEST_SEED_PREFIX[network.version]:
        raise AddressProblem(TOO_WIDE)
    return str(network)


def checked_exclusion(value: object) -> str:
    """An excluded address or range as stored, in canonical form. Any address or range: an exclusion
    only takes addresses away. Raises ``AddressProblem``."""
    return str(parse_network(value))


def is_scan_target(network: Network) -> bool:
    """Whether a seed range is scanned as it is: an IPv4 range, or one IPv6 address."""
    return network.version == 4 or network.prefixlen == 128


def merged(spans: Iterable[Span]) -> List[Span]:
    """``spans`` in order, those that touch or overlap joined."""
    joined: List[List[int]] = []
    for first, last in sorted(spans):
        if joined and first <= joined[-1][1] + 1:
            joined[-1][1] = max(joined[-1][1], last)
        else:
            joined.append([first, last])
    return [(first, last) for first, last in joined]


def spans_of(networks: Iterable[Network], version: int) -> List[Span]:
    """The addresses of ``networks`` of one IP version, as merged integer spans."""
    return merged((int(network.network_address), int(network.broadcast_address)) for network in networks if network.version == version)


def without(spans: List[Span], holes: List[Span]) -> List[Span]:
    """``spans`` without ``holes`` (both merged)."""
    kept: List[Span] = []
    start = 0
    for first, last in spans:
        # A hole that ends before this span ends before every later one too.
        while start < len(holes) and holes[start][1] < first:
            start += 1
        cursor = first
        index = start
        while cursor <= last and index < len(holes) and holes[index][0] <= last:
            hole_first, hole_last = holes[index]
            if hole_first > cursor:
                kept.append((cursor, hole_first - 1))
            cursor = max(cursor, hole_last + 1)
            index += 1
        if cursor <= last:
            kept.append((cursor, last))
    return kept


def networks_of(spans: Iterable[Span], version: int) -> List[str]:
    """The fewest ranges that hold exactly ``spans``, in canonical form and in order."""
    kind = ipaddress.IPv4Address if version == 4 else ipaddress.IPv6Address
    return [str(network) for first, last in spans for network in ipaddress.summarize_address_range(kind(first), kind(last))]


class AddressSet:
    """The addresses of many ranges, for asking about one of them at a time: a scan's result can name
    65,536 hosts, and a customer can have 500 ranges."""

    def __init__(self, networks: Iterable[Network] = ()) -> None:
        networks = list(networks)
        self.spans = {version: spans_of(networks, version) for version in (4, 6)}

    def __contains__(self, address: Address) -> bool:
        spans = self.spans[address.version]
        at = bisect_right(spans, int(address), key=lambda span: span[0]) - 1
        return at >= 0 and spans[at][1] >= int(address)


def address_count(networks: Iterable[Network], exclude: Iterable[Network] = ()) -> Dict[int, int]:
    """The distinct addresses ``networks`` hold, by IP version, each once and none in ``exclude``:
    the runner's count when it admits a job (``runner.addresses.Plan``), which the contract test
    compares with this one."""
    networks, exclude = list(networks), list(exclude)
    counts = {}
    for version in (4, 6):
        counts[version] = sum(last - first + 1 for first, last in without(spans_of(networks, version), spans_of(exclude, version)))
    return counts


def overlapping(networks: Sequence[Network], others: Iterable[Network]) -> List[bool]:
    """For each of ``networks``, whether any of ``others`` shares an address with it."""
    others = list(others)
    theirs = {version: spans_of(others, version) for version in (4, 6)}
    found = []
    for network in networks:
        spans = theirs[network.version]
        # Merged spans don't touch, so only the last one starting before this range ends can reach into it.
        last = bisect_right(spans, int(network.broadcast_address), key=lambda span: span[0]) - 1
        found.append(last >= 0 and spans[last][1] >= int(network.network_address))
    return found
