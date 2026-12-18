"""The runner's job bodies (``easm-runner/runner/models.py``), built from values CoPilot has already
checked (#1468).

The runner checks every body again and refuses what it won't run. These builders keep CoPilot inside
its rules and limits, which are copied here (the contract test compares them with the runner's own,
and sends every body through the runner's model and admission): addresses and ranges in canonical
form, scan targets no wider than the runner takes, names in the runner's shape, and no more
addresses, names or ports than one job may hold. Anything else is a ``ValueError``, a bug in the
caller, which checks its values first and splits its work into jobs. An option left at None is left
out, so the runner's default applies.

Whether an address is public is the caller's check (``addresses.checked_seed_range``), and the
runner's again: a builder takes documentation addresses, as the runner's own tests do.
"""

import ipaddress
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

from app.attack_surface.utils.addresses import Network
from app.attack_surface.utils.addresses import address_count
from app.attack_surface.utils.names import normalize

KINDS = ("scan", "discover", "probe")
PROFILES = ("daily", "weekly", "udp")
#: subfinder's passive sources the runner uses unless a job names its own, and those a job may add.
DEFAULT_SOURCES = ("crtsh", "scanmalware", "commoncrawl")
OPT_IN_SOURCES = ("rapiddns", "anubis", "thc", "crtname")

MAX_SCAN_TARGETS = 4096
MAX_EXTRA_PORTS = 256
#: Addresses one scan may hold, after its exclusions (the runner counts them at admission).
MAX_IPV4_ADDRESSES = 65536
MAX_IPV6_ADDRESSES = 4096
#: The widest IPv4 range one scan target may name (an IPv6 target is one address).
MIN_SCAN_PREFIX = 16
MAX_DOMAINS = 100
MAX_NAMES = 20000
MAX_REVERSE = 4096
#: The widest IPv4 range one reverse-DNS lookup may name (4,096 addresses).
MIN_REVERSE_PREFIX = 20
#: Addresses one discovery may look up reverse-DNS names for, both IP versions together.
MAX_REVERSE_ADDRESSES = 4096
MAX_PROBE_TARGETS = 5000
MAX_PROBE_ADDRESSES = 16
MAX_PROBE_PORTS = 32

#: Inclusive bounds of the options.
SCAN_TIMEOUT = (300, 604800)
DISCOVER_TIMEOUT = (60, 86400)
PROBE_TIMEOUT = (60, 86400)
MAX_RATE = (1, 100000)
MAX_NAMES_OPTION = (1, 50000)


def _once(values: Iterable[Any]) -> List[Any]:
    return list(dict.fromkeys(values))


def _number(value: Any, bounds: Tuple[int, int], what: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not bounds[0] <= value <= bounds[1]:
        raise ValueError(f"{what} is outside {bounds[0]}-{bounds[1]}")
    return value


def _ports(values: Iterable[Any], limit: int, what: str) -> List[int]:
    ports = sorted({_number(value, (1, 65535), what) for value in values})
    if len(ports) > limit:
        raise ValueError(f"more than {limit} {what}")
    return ports


def _network(text: Any, what: str) -> Network:
    """``text`` as a network, when it is one in canonical form (``str()`` of the network: a single
    address is a /32 or /128, and a range has no host bits)."""
    try:
        network = ipaddress.ip_network(text) if isinstance(text, str) else None
    except ValueError:
        network = None
    if network is None or str(network) != text:
        raise ValueError(f"{what} must be an address or range in canonical form")
    return network


def _target(text: Any, min_ipv4_prefix: int, what: str) -> Network:
    """A target the runner takes: an IPv4 range no wider than ``min_ipv4_prefix``, or one IPv6 address."""
    network = _network(text, what)
    if network.prefixlen < (min_ipv4_prefix if network.version == 4 else 128):
        raise ValueError(f"{what} must be an IPv4 range no wider than a /{min_ipv4_prefix}, or one IPv6 address")
    return network


def _address(text: Any) -> str:
    try:
        address = ipaddress.ip_address(text) if isinstance(text, str) else None
    except ValueError:
        address = None
    if address is None or str(address) != text:
        raise ValueError("a probed address must be one address in canonical form")
    return text


def _name(text: Any) -> str:
    if normalize(text) != text:
        raise ValueError("a domain or name must be in the runner's form: lower case, without its final dot")
    return text


def scan_job(
    profile: str,
    targets: Iterable[str],
    exclude: Iterable[str] = (),
    extra_ports: Iterable[int] = (),
    *,
    timeout_seconds: Optional[int] = None,
    max_rate: Optional[int] = None,
    ssl_enum_ciphers: bool = False,
) -> Dict[str, Any]:
    """A scan of ``targets`` (canonical, public, each an IPv4 range or one IPv6 address) by
    ``profile``, without ``exclude``. ``extra_ports`` go to a daily scan's must-not-miss pass only."""
    if profile not in PROFILES:
        raise ValueError("unknown profile")
    targets = _once(targets)
    exclude = _once(exclude)
    if not 1 <= len(targets) <= MAX_SCAN_TARGETS or len(exclude) > MAX_SCAN_TARGETS:
        raise ValueError(f"a scan takes 1 to {MAX_SCAN_TARGETS} targets and at most as many exclusions")
    counts = address_count(
        [_target(target, MIN_SCAN_PREFIX, "a scan target") for target in targets],
        [_network(text, "an exclusion") for text in exclude],
    )
    if counts[4] > MAX_IPV4_ADDRESSES or counts[6] > MAX_IPV6_ADDRESSES:
        raise ValueError(f"a scan holds at most {MAX_IPV4_ADDRESSES} IPv4 and {MAX_IPV6_ADDRESSES} IPv6 addresses")
    if not counts[4] + counts[6]:
        raise ValueError("the exclusions leave nothing to scan")
    ports = _ports(extra_ports, MAX_EXTRA_PORTS, "extra ports")
    if ports and profile != "daily":
        raise ValueError("extra ports are for a daily scan")
    options: Dict[str, Any] = {}
    if timeout_seconds is not None:
        options["timeout_seconds"] = _number(timeout_seconds, SCAN_TIMEOUT, "timeout_seconds")
    if max_rate is not None:
        options["max_rate"] = _number(max_rate, MAX_RATE, "max_rate")
    if ssl_enum_ciphers:
        options["ssl_enum_ciphers"] = True
    body: Dict[str, Any] = {"kind": "scan", "profile": profile, "targets": targets}
    if exclude:
        body["exclude"] = exclude
    if ports:
        body["extra_ports"] = ports
    if options:
        body["options"] = options
    return body


def discover_job(
    domains: Iterable[str] = (),
    names: Iterable[str] = (),
    reverse: Iterable[str] = (),
    *,
    timeout_seconds: Optional[int] = None,
    sources: Optional[Iterable[str]] = None,
    max_names: Optional[int] = None,
) -> Dict[str, Any]:
    """A discovery: ``domains`` searched in passive sources, ``names`` resolved as they are, and the
    reverse-DNS names of ``reverse`` (public addresses or IPv4 ranges no wider than /20)."""
    domains, names, reverse = _once(domains), _once(names), _once(reverse)
    if not (domains or names or reverse):
        raise ValueError("a discovery needs a domain, a name or an address")
    if len(domains) > MAX_DOMAINS or len(names) > MAX_NAMES or len(reverse) > MAX_REVERSE:
        raise ValueError("too many domains, names or addresses for one discovery")
    for name in domains + names:
        _name(name)
    counts = address_count(_target(text, MIN_REVERSE_PREFIX, "a reverse lookup") for text in reverse)
    if counts[4] + counts[6] > MAX_REVERSE_ADDRESSES:
        raise ValueError(f"a discovery looks up at most {MAX_REVERSE_ADDRESSES} addresses' names")
    options: Dict[str, Any] = {}
    if timeout_seconds is not None:
        options["timeout_seconds"] = _number(timeout_seconds, DISCOVER_TIMEOUT, "timeout_seconds")
    if sources is not None:
        chosen = _once(sources)
        if any(source not in DEFAULT_SOURCES + OPT_IN_SOURCES for source in chosen):
            raise ValueError("unknown source")
        options["sources"] = chosen
    if max_names is not None:
        options["max_names"] = _number(max_names, MAX_NAMES_OPTION, "max_names")
    body: Dict[str, Any] = {"kind": "discover"}
    for key, values in (("domains", domains), ("names", names), ("reverse", reverse)):
        if values:
            body[key] = values
    if options:
        body["options"] = options
    return body


def probe_job(
    targets: Iterable[Tuple[str, Iterable[str]]],
    http_ports: Iterable[int] = (80, 443),
    tls_ports: Iterable[int] = (443,),
    *,
    timeout_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    """A probe of names over HTTP and TLS, each with the public addresses it resolved to, which are
    the only ones the probes connect to."""
    entries = []
    for name, addresses in targets:
        addresses = _once(_address(address) for address in addresses)
        if not 1 <= len(addresses) <= MAX_PROBE_ADDRESSES:
            raise ValueError(f"a probed name takes 1 to {MAX_PROBE_ADDRESSES} addresses")
        entries.append({"name": _name(name), "addresses": addresses})
    if not 1 <= len(entries) <= MAX_PROBE_TARGETS:
        raise ValueError(f"a probe takes 1 to {MAX_PROBE_TARGETS} names")
    http = _ports(http_ports, MAX_PROBE_PORTS, "HTTP ports")
    tls = _ports(tls_ports, MAX_PROBE_PORTS, "TLS ports")
    if not (http or tls):
        raise ValueError("a probe needs a port")
    body: Dict[str, Any] = {"kind": "probe", "targets": entries, "http_ports": http, "tls_ports": tls}
    if timeout_seconds is not None:
        body["options"] = {"timeout_seconds": _number(timeout_seconds, PROBE_TIMEOUT, "timeout_seconds")}
    return body
