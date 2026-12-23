"""Which addresses the runner may scan or probe, and how a job's targets become Nmap's lists.

The runner checks every target itself, whatever the backend checked before: a mistyped
range must never become a scan of someone else's network or of the MSSP's own internal
space. A target is an IPv4 address or range no wider than /16, or a single IPv6 address
(IPv6 space can't be swept; its addresses come from AAAA records). Every address must be
public: ``is_global``, and no address in any block of NEVER_PUBLIC.
"""

from __future__ import annotations

import bisect
import ipaddress
import socket
from collections.abc import Iterable
from collections.abc import Iterator
from typing import Union

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

#: Blocks a target may not reach into: IANA's special-purpose blocks that aren't globally
#: reachable, and those ``is_global`` calls public on some Python versions (multicast, and
#: NAT64, 6to4, Teredo, IPv4-compatible or -mapped, which stand for another address).
#: ``is_global`` alone judges a range by its first and last address, so it calls
#: 192.0.0.0/16 public though it holds two reserved /24s: a range must overlap none of these.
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
#: The widest IPv4 range one target may name.
MIN_IPV4_PREFIX = 16
#: The widest IPv4 range a reverse-DNS lookup may name (4,096 addresses).
MIN_REVERSE_PREFIX = 20
CHUNK_SIZE = 256


class TargetProblem(ValueError):
    """A target the runner refuses. ``code`` is what the 422 names: never the target itself."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def parse_network(text: str) -> Network:
    """`text` as an address or a CIDR range, host bits allowed, without an IPv6 scope id."""
    if not isinstance(text, str) or not text or len(text) > 64 or "%" in text or text != text.strip():
        raise TargetProblem("not_an_address")
    try:
        return ipaddress.ip_network(text, strict=False)
    except ValueError:
        raise TargetProblem("not_an_address") from None


def parse_address(text: str) -> Address:
    if not isinstance(text, str) or not text or len(text) > 45 or "%" in text or text != text.strip():
        raise TargetProblem("not_an_address")
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        raise TargetProblem("not_an_address") from None


def _within(network: Network, others: Iterable[Network]) -> bool:
    return any(network.version == other.version and network.subnet_of(other) for other in others)


def _overlaps(network: Network, others: Iterable[Network]) -> bool:
    return any(network.version == other.version and network.overlaps(other) for other in others)


def allowed_networks(texts: Iterable[str]) -> tuple[Network, ...]:
    """Settings.test_public_networks as networks (tests only)."""
    return tuple(ipaddress.ip_network(text) for text in texts)


def is_public(network: Network, allow: tuple[Network, ...] = ()) -> bool:
    if allow and _within(network, allow):
        return True
    return network.is_global and not _overlaps(network, NEVER_PUBLIC)


def scan_target(text: str, *, min_ipv4_prefix: int = MIN_IPV4_PREFIX) -> Network:
    """A target's shape: an IPv4 address or range no wider than /16 (or `min_ipv4_prefix`), or one IPv6 address."""
    network = parse_network(text)
    if network.version == 6 and network.prefixlen != 128:
        raise TargetProblem("ipv6_range")
    if network.version == 4 and network.prefixlen < min_ipv4_prefix:
        raise TargetProblem("too_wide")
    return network


def exclusion(text: str) -> Network:
    """An exclusion only removes addresses, so any address or range is accepted."""
    return parse_network(text)


def check_public(network: Network, allow: tuple[Network, ...] = ()) -> Network:
    if not is_public(network, allow):
        raise TargetProblem("not_public")
    return network


def _intervals(networks: Iterable[Network]) -> list[tuple[int, int]]:
    """The networks as sorted, merged [first, last] integer intervals."""
    spans = sorted((int(n.network_address), int(n.broadcast_address)) for n in networks)
    merged: list[list[int]] = []
    for first, last in spans:
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return [(first, last) for first, last in merged]


def _subtract(spans: list[tuple[int, int]], holes: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """`spans` without `holes` (both sorted and merged)."""
    result: list[tuple[int, int]] = []
    starts = [first for first, _ in holes]
    for first, last in spans:
        cursor = first
        index = max(bisect.bisect_right(starts, first) - 1, 0)
        while cursor <= last and index < len(holes):
            hole_first, hole_last = holes[index]
            if hole_last < cursor:
                index += 1
                continue
            if hole_first > last:
                break
            if hole_first > cursor:
                result.append((cursor, hole_first - 1))
            cursor = max(cursor, hole_last + 1)
            index += 1
        if cursor <= last:
            result.append((cursor, last))
    return result


class Plan:
    """A job's addresses per family, once each, without the excluded ones, in address order."""

    def __init__(self, targets: Iterable[Network], exclusions: Iterable[Network] = ()) -> None:
        targets = list(targets)
        exclusions = list(exclusions)
        self.spans: dict[int, list[tuple[int, int]]] = {}
        self.excluded = 0
        for version in (4, 6):
            spans = _intervals(n for n in targets if n.version == version)
            kept = _subtract(spans, _intervals(n for n in exclusions if n.version == version))
            self.excluded += sum(last - first + 1 for first, last in spans) - sum(last - first + 1 for first, last in kept)
            self.spans[version] = kept

    def count(self, version: int | None = None) -> int:
        versions = (4, 6) if version is None else (version,)
        return sum(last - first + 1 for v in versions for first, last in self.spans[v])

    def addresses(self, version: int) -> Iterator[Address]:
        make = ipaddress.IPv4Address if version == 4 else ipaddress.IPv6Address
        for first, last in self.spans[version]:
            for value in range(first, last + 1):
                yield make(value)


def chunks(addresses: Iterable[Address], size: int = CHUNK_SIZE) -> Iterator[list[Address]]:
    chunk: list[Address] = []
    for address in addresses:
        chunk.append(address)
        if len(chunk) >= size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def ranges(chunk: Iterable[Address]) -> list[str]:
    """The fewest ranges that hold exactly these addresses."""
    return [str(network) for network in ipaddress.collapse_addresses(ipaddress.ip_network(address) for address in chunk)]


def local_source(address: Address) -> str | None:
    """The local address the kernel would send from to reach `address`. No packet is sent:
    connecting a UDP socket only picks the route."""
    family = socket.AF_INET if address.version == 4 else socket.AF_INET6
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as sock:
            sock.connect((str(address), 9))
            return sock.getsockname()[0]
    except OSError:
        return None
