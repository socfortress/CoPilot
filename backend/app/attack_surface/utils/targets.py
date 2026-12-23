"""Which addresses one port scan takes (#1468). Pure.

A scan takes the hosts that come first (what the names resolve to, what answered before), and with the
room that is left it sweeps the rest of the declared IPv4 ranges, which nothing answered from. A range
too large for one night is swept in turns: each sweep starts after the last address of the one before,
and wraps round.

What the runner is sent is the same addresses as few ranges, with what to leave out of them beside
(``exclude``), so an exclusion is checked twice: here, and by the runner's own count.
"""

import ipaddress
from bisect import bisect_right
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Tuple

from app.attack_surface.utils.addresses import Address
from app.attack_surface.utils.addresses import Span
from app.attack_surface.utils.addresses import merged
from app.attack_surface.utils.addresses import networks_of
from app.attack_surface.utils.addresses import without
from app.attack_surface.utils.jobs import MAX_IPV4_ADDRESSES
from app.attack_surface.utils.jobs import MAX_IPV6_ADDRESSES
from app.attack_surface.utils.jobs import MAX_SCAN_TARGETS
from app.attack_surface.utils.jobs import MIN_SCAN_PREFIX


class Sweep(NamedTuple):
    """The part of the silent addresses one scan takes, in the order they are taken."""

    first: int
    last: int
    count: int

    def noted(self) -> Dict[str, Any]:
        """As the job keeps it, for the next sweep to go on from."""
        return {"from": str(ipaddress.IPv4Address(self.first)), "to": str(ipaddress.IPv4Address(self.last)), "count": self.count}


class Targets(NamedTuple):
    targets: List[str]
    exclude: List[str]
    hosts: int
    sweep: Optional[Sweep]


def size(spans: Iterable[Span]) -> int:
    return sum(last - first + 1 for first, last in spans)


def nth(spans: List[Span], index: int) -> int:
    """The address at ``index`` of those in ``spans``."""
    for first, last in spans:
        if index <= last - first:
            return first + index
        index -= last - first + 1
    raise IndexError("past the last address")


def within(spans: List[Span], others: List[Span]) -> List[Span]:
    """What two sets of addresses share (both merged)."""
    return without(spans, without(spans, others))


def _in_turn(spans: List[Span], start: int) -> List[Span]:
    """``spans`` from ``start`` on, then those before it."""
    ahead = [(max(first, start), last) for first, last in spans if last >= start]
    return ahead + [(first, min(last, start - 1)) for first, last in spans if first < start]


def _take(spans: List[Span], start: int, count: int) -> Tuple[List[Span], Optional[Sweep]]:
    taken: List[Span] = []
    left = count
    for first, last in _in_turn(spans, start):
        if left <= 0:
            break
        end = min(last, first + left - 1)
        taken.append((first, end))
        left -= end - first + 1
    if not taken:
        return [], None
    return merged(taken), Sweep(taken[0][0], taken[-1][1], count - left)


def _ranges(spans: List[Span], version: int) -> List[str]:
    """As the runner takes them: no IPv4 range wider than a /16."""
    found = []
    for text in networks_of(spans, version):
        network = ipaddress.ip_network(text)
        wide = version == 4 and network.prefixlen < MIN_SCAN_PREFIX
        found.extend(str(part) for part in network.subnets(new_prefix=MIN_SCAN_PREFIX)) if wide else found.append(text)
    return found


def _joined(chosen: List[Span], holes: List[Span]) -> List[Span]:
    """``chosen`` with the gaps between them filled where a gap is all ``holes``."""
    starts = [first for first, _ in holes]
    joined: List[Span] = []
    for first, last in chosen:
        if joined:
            gap_first, gap_last = joined[-1][1] + 1, first - 1
            at = bisect_right(starts, gap_first) - 1
            if at >= 0 and holes[at][1] >= gap_last:
                joined[-1] = (joined[-1][0], last)
                continue
        joined.append((first, last))
    return joined


def _written(chosen: List[Span], holes: List[Span], singles: List[str]) -> Optional[Tuple[List[str], List[str]]]:
    """``chosen`` as the runner's targets and exclusions, or None when it can't be told in as many as one
    job may hold."""
    joined = _joined(chosen, holes)
    targets, exclude = _ranges(joined, 4) + singles, networks_of(without(joined, chosen), 4)
    if len(targets) <= MAX_SCAN_TARGETS and len(exclude) <= MAX_SCAN_TARGETS:
        return targets, exclude
    targets = _ranges(chosen, 4) + singles
    return (targets, []) if len(targets) <= MAX_SCAN_TARGETS else None


def choose(
    first: Sequence[Address],
    silent: List[Span],
    holes: List[Span],
    *,
    room: int,
    sweep_room: Optional[int] = None,
    start: int = 0,
) -> Optional[Targets]:
    """At most ``room`` hosts: those of ``first``, in order, then ``silent`` ones from ``start`` on, at most
    ``sweep_room``. ``holes`` are the declared addresses that may not be scanned. None when nothing is left.

    ``first`` and ``silent`` hold no address of ``holes``: the caller has taken them out."""
    hosts = list(dict.fromkeys(first))[: min(room, MAX_SCAN_TARGETS)]
    ipv4 = [int(host) for host in hosts if host.version == 4]
    ipv6 = [host for host in hosts if host.version == 6][:MAX_IPV6_ADDRESSES]
    count = max(min(room - len(hosts), MAX_IPV4_ADDRESSES - len(ipv4), size(silent)), 0)
    if sweep_room is not None:
        count = min(count, max(sweep_room, 0))
    singles = [f"{host}/128" for host in sorted(ipv6)]
    while True:
        swept, sweep = _take(silent, start, count)
        chosen = merged([(host, host) for host in ipv4] + swept)
        if not chosen and not ipv6:
            return None
        written = _written(chosen, holes, singles)
        if written:
            return Targets(*written, hosts=size(chosen) + len(ipv6), sweep=sweep)
        # More ranges than one job holds. Without a sweep they never are: a host is at most one.
        count //= 2


def resume(sweep: Optional[Dict[str, Any]], silent: List[Span], covered: Optional[List[Span]] = None) -> int:
    """Where the next sweep starts: after the one a job noted, or, when that job was stopped, at the first
    of its addresses it hadn't got to. ``covered``: what it had."""
    if not sweep:
        return 0
    first, last = int(ipaddress.IPv4Address(sweep["from"])), int(ipaddress.IPv4Address(sweep["to"]))
    if covered is not None:
        for part in [(first, last)] if first <= last else [(first, 2**32 - 1), (0, last)]:
            missed = without(within([part], silent), covered)
            if missed:
                return missed[0][0]
    return last + 1
