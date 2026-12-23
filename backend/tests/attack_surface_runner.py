"""An internet to scan and a copilot-easm that scans it, for the attack surface tests (#1468). No network,
no Nmap: both live in this process.

``Net`` is what there is: names and where they lead, hosts and what answers on their ports, websites. A
test changes it between two nights. ``FakeRunner`` is the runner's HTTP API behind an
``httpx.MockTransport``: it keeps jobs by the runner's rules and writes the records the runner would for
that ``Net``.

``test_attack_surface_runner_contract.py`` has the real runner's code scan the same ``Net`` and demands the
same records, so what the other tests are given is what a runner writes. Change the two together.
"""

import base64
import hashlib
import ipaddress
import json
from collections import Counter
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timedelta
from functools import cached_property
from typing import Any
from typing import Callable
from typing import Dict
from typing import Iterable
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple
from uuid import uuid4

import httpx

from app.attack_surface.services.runner_client import SCHEMA
from app.attack_surface.services.runner_client import TOOLS
from app.attack_surface.utils.jobs import DEFAULT_SOURCES
from app.attack_surface.utils.jobs import OPT_IN_SOURCES
from app.attack_surface.utils.jobs import PROFILES

TOKEN = "e" * 40
VERSION = "0.2.1"
NMAP = "7.993"
USER_AGENT = f"CoPilot-EASM/{VERSION} (authorised external attack surface scan)"
#: The address the runner is told it is known by on the internet.
SCANNER = "203.0.113.250"

#: The ports the fake's "top ports" pass asks: an invented list, not Nmap's.
TOP = frozenset([*range(1, 993), 1433, 3306, 3389, 5432, 5900, 8080, 8443, 9200])
MUST_NOT_MISS = frozenset(
    [21, 22, 23, 25, 53, 80, 110, 135, 139, 143, 389, 443, 445, 636, 993, 995, 1433, 1521, 2375, 2376, 3306, 3389]
    + [5432, 5900, 5985, 5986, 6379, 8080, 8443, 9200, 11211, 27017],
)
EVERY = frozenset(range(1, 65536))
UDP = frozenset([53, 123, 161, 500, 1900, 5353, 11211])
PASSES = {"daily": ("top_ports", "must_not_miss"), "weekly": ("all_ports",), "udp": ("udp",)}
CHUNK = 256
MAX_ENRICHED = 256

#: What a pass said -> what the host is then, the first that applies.
_HOST_STATES = (("no_route", "no_route"), ("done", "up"), ("timed_out", "timed_out"))
_COUNTED_AS = {"no_route": "hosts_no_route", "up": "hosts_up", "timed_out": "hosts_timed_out", "missing": "hosts_missing"}

CIPHERS = "ssl-enum-ciphers"
TLS_SCRIPTS = ("ssl-cert", "ssl-date", "tls-alpn", "sslv2", "ssl-dh-params", CIPHERS)
UDP_SCRIPTS = ("dns-recursion", "ntp-info", "snmp-info", "ike-version", "memcached-info")


def stamp(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds") + "Z"


def listed(ports: Iterable[int]) -> str:
    """Ports as Nmap writes a list: ``21-23,25``."""
    parts: List[List[int]] = []
    for port in sorted(ports):
        if parts and parts[-1][1] == port - 1:
            parts[-1][1] = port
        else:
            parts.append([port, port])
    return ",".join(str(low) if low == high else f"{low}-{high}" for low, high in parts)


# --- what there is --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Cert:
    names: Tuple[str, ...]
    issued: datetime = datetime(2026, 11, 1)
    expires: datetime = datetime(2027, 11, 1)
    addresses: Tuple[str, ...] = ()
    bits: int = 2048
    self_signed: bool = False
    serial: int = 1

    @property
    def sha256(self) -> str:
        return hashlib.sha256(repr(self).encode()).hexdigest()

    @property
    def issuer(self) -> str:
        return self.names[0] if self.self_signed else "Example CA"

    def nmap(self) -> Dict[str, Any]:
        """As ``ssl-cert``'s data."""
        return {
            "subject": {"commonName": self.names[0]},
            "issuer": {"commonName": self.issuer},
            "san": {"dns": list(self.names), "ip": list(self.addresses)},
            "not_before": self.issued.isoformat(),
            "not_after": self.expires.isoformat(),
            "sig_algo": "sha256WithRSAEncryption",
            "pubkey": {"type": "rsa", "bits": self.bits},
            "md5": None,
            "sha1": None,
            "sha256": self.sha256,
        }

    def probe(self) -> Dict[str, Any]:
        """As a ``web`` or ``tls`` record's ``certificate``."""
        return {
            "subject_dn": f"CN={self.names[0]}",
            "subject_cn": self.names[0],
            "subject_org": [],
            "san": [*self.names, *self.addresses],
            "issuer_dn": f"CN={self.issuer}",
            "issuer_cn": self.issuer,
            "issuer_org": [],
            "serial": None,
            "not_before": stamp(self.issued),
            "not_after": stamp(self.expires),
            "self_signed": self.self_signed,
            "mismatched": False,
            "expired": False,
            "wildcard": False,
            "md5": None,
            "sha1": None,
            "sha256": self.sha256,
        }


def port(
    name: Optional[str] = None,
    *,
    connect_state: str = "open",
    scripts: Optional[Dict[str, Any]] = None,
    **service: Any,
) -> Dict[str, Any]:
    """An open port: Nmap's fields for its service, and what each script gives there
    (``{"output", "data", "outcome", "reason"}``, none of them when it has nothing to say)."""
    said = {"name": name, "method": "probed", "conf": 10, **service} if name else None
    return {"service": said, "scripts": scripts or {}, "connect_state": connect_state}


def guessed(name: str) -> Dict[str, Any]:
    """A port that Nmap only knows by its number."""
    return port(name, method="table", conf=3)


def https(
    cert: Cert,
    product: str = "nginx",
    version: str = "1.24.0",
    scripts: Optional[Dict[str, Any]] = None,
    **service: Any,
) -> Dict[str, Any]:
    shown = {"ssl-cert": {"output": f"Subject: commonName={cert.names[0]}", "data": cert.nmap()}, "sslv2": {}, "ssl-dh-params": {}}
    return port("http", product=product, version=version, tunnel="ssl", scripts={**shown, **(scripts or {})}, **service)


def ssh(version: str = "9.2p1", key: str = "one") -> Dict[str, Any]:
    keys = {"keys": [{"type": "ssh-ed25519", "bits": 256, "md5": None, "sha256": host_key(key)[1]}]}
    return port("ssh", product="OpenSSH", version=version, scripts={"ssh-hostkey": {"output": "  256 aa:bb (ED25519)", "data": keys}})


def host_key(key: str) -> Tuple[bytes, str]:
    """An SSH host key, and its fingerprint as OpenSSH prints it."""
    blob = b"\x00\x00\x00\x0bssh-ed25519" + key.encode()
    return blob, base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


@dataclass
class Host:
    tcp: Dict[int, Dict[str, Any]] = field(default_factory=dict)
    udp: Dict[int, Dict[str, Any]] = field(default_factory=dict)
    #: What its other ports are: ``filtered`` behind a firewall, ``closed`` without one.
    rest: str = "filtered"
    host_scripts: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    #: The passes it runs out of time in.
    timeout: Tuple[str, ...] = ()
    no_route: bool = False
    missing: bool = False


_NOBODY = Host()


class Net:
    def __init__(self) -> None:
        #: name -> ``{"a", "aaaa", "cname"}``
        self.names: Dict[str, Dict[str, List[str]]] = {}
        #: A name -> what every name right under it resolves to that has no record of its own.
        self.wildcards: Dict[str, Dict[str, List[str]]] = {}
        #: name -> the passive sources that list it.
        self.listed: Dict[str, List[str]] = {}
        self.ptr: Dict[str, List[str]] = {}
        #: address -> ``{"cdn": "cloudflare"}``, or ``waf`` or ``cloud``.
        self.edges: Dict[str, Dict[str, str]] = {}
        self.hosts: Dict[str, Host] = {}
        #: (name, port) -> what httpx gets at the ``address`` the name leads it to, or its ``status`` when that
        #: isn't an answer. ``anywhere``: it gets that at every other address too.
        self.sites: Dict[Tuple[str, int], Dict[str, Any]] = {}
        #: (address, port, name) -> what tlsx gets.
        self.tls: Dict[Tuple[str, int, str], Dict[str, Any]] = {}
        #: The passes that lose packets on the way out.
        self.send_errors: Set[str] = set()
        #: The enrichment passes that stop with an error, and ``subfinder``.
        self.failing: Set[str] = set()

    def name(self, name: str, *addresses: str, cname: Sequence[str] = (), listed: Sequence[str] = ()) -> None:
        self.names[name] = answer(*addresses, cname=cname)
        if listed:
            self.listed[name] = list(listed)

    def host(self, address: str, tcp: Optional[Dict[int, Dict[str, Any]]] = None, **more: Any) -> Host:
        self.hosts[address] = Host(tcp=dict(tcp or {}), **more)
        return self.hosts[address]

    def site(self, name: str, address: str, cert: Optional[Cert] = None, anywhere: bool = False, **page: Any) -> None:
        """A website: over TLS with ``cert`` and a redirect on port 80, else on port 80 only. A platform's is
        ``anywhere``: its names lead to other addresses at every lookup, and all of them have it."""
        shown = {"status_code": 200, "title": name, "server": "nginx/1.24.0", "certificate": cert, **page}
        at = {"address": address, "anywhere": anywhere}
        self.sites[(name, 443 if cert else 80)] = {"scheme": "https" if cert else "http", **at, **shown}
        if cert:
            self.sites[(name, 80)] = {"scheme": "http", **at, "status_code": 301, "location": f"https://{name}/"}
            self.tls[(address, 443, name)] = {"version": "tls13", "cipher": "TLS_AES_128_GCM_SHA256", "certificate": cert}

    def resolve(self, name: str) -> Dict[str, List[str]]:
        return self.names.get(name) or self.wildcards.get(name.partition(".")[2]) or answer()


def answer(*addresses: str, cname: Sequence[str] = ()) -> Dict[str, List[str]]:
    return {"a": [a for a in addresses if ":" not in a], "aaaa": [a for a in addresses if ":" in a], "cname": list(cname)}


# --- what the runner writes -----------------------------------------------------------------------------


class Times(NamedTuple):
    start: datetime
    end: datetime

    def at(self, part: int, parts: int) -> datetime:
        return (self.start + (self.end - self.start) * part / max(parts, 1)).replace(microsecond=0)


def _in_order(texts: Iterable[str]) -> List[str]:
    return sorted(texts, key=lambda text: (ipaddress.ip_address(text).version, ipaddress.ip_address(text)))


def _addresses(targets: Iterable[str], exclude: Iterable[str] = ()) -> Dict[int, List[Any]]:
    left_out = [ipaddress.ip_network(text) for text in exclude]
    found: Dict[int, Set[Any]] = {4: set(), 6: set()}
    for network in map(ipaddress.ip_network, targets):
        found[network.version].update(network)
    for network in left_out:
        found[network.version] -= {address for address in found[network.version] if address in network}
    return {version: sorted(addresses) for version, addresses in found.items()}


class Work:
    """One job's results. ``units``: how many parts it has that a stopped job keeps once they're done."""

    units = 1

    def __init__(self, net: Net, body: Dict[str, Any], scanner: Sequence[str] = (SCANNER,)) -> None:
        self.net = net
        self.body = body
        self.scanner = list(scanner)
        self.warnings: Counter = Counter()

    def records(self, done: int) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def details(self, done: int, times: Times) -> Dict[str, Any]:
        raise NotImplementedError


class Discovery(Work):
    def _names(self) -> Dict[str, Dict[str, Any]]:
        domains, given = self.body.get("domains", []), self.body.get("names", [])
        found = {name: {"origins": [], "sources": []} for name in [*domains, *given]}
        for origin, names in (("domain", domains), ("given", given)):
            for name in names:
                found[name]["origins"].append(origin)
        if "subfinder" in self.net.failing and self._sources():
            self.warnings["subfinder_failed"] = 1
            return found
        for name, sources in sorted(self.net.listed.items()):
            used = sorted(set(sources) & set(self._sources()))
            if used and any(name == domain or name.endswith(f".{domain}") for domain in domains):
                entry = found.setdefault(name, {"origins": [], "sources": []})
                entry["origins"].append("subfinder")
                entry["sources"] = used
        return found

    def _sources(self) -> List[str]:
        return list(self.body.get("options", {}).get("sources", DEFAULT_SOURCES)) if self.body.get("domains") else []

    def records(self, done: int) -> List[Dict[str, Any]]:
        names, addresses = [], defaultdict(set)
        for name, entry in sorted(self._names().items()):
            said, parent = self.net.resolve(name), name.partition(".")[2]
            other = self.net.wildcards.get(parent) if "." in parent else None
            for address in said["a"] + said["aaaa"]:
                addresses[address].add(name)
            names.append(
                {"type": "name", "name": name, **entry, "resolved": any(said.values()), **said, "wildcard": _is_wildcard(said, other)},
            )
        found = [
            {
                "type": "address",
                "address": address,
                "family": ipaddress.ip_address(address).version,
                "public": not address.startswith("10."),
                "names": sorted(addresses[address]),
                "edge": {kind: self.net.edges[address].get(kind) for kind in ("cdn", "waf", "cloud")}
                if address in self.net.edges
                else None,
            }
            for address in _in_order(addresses)
        ]
        asked = _addresses(self.body.get("reverse", []))
        reverse = [
            {"type": "reverse", "address": str(address), "names": self.net.ptr[str(address)]}
            for address in asked[4] + asked[6]
            if self.net.ptr.get(str(address))
        ]
        return names + found + reverse

    def details(self, done: int, times: Times) -> Dict[str, Any]:
        records = self.records(done)
        counts = Counter(record["type"] for record in records)
        return {
            "sources": self._sources(),
            "tools": {tool: "1.0.0" for tool in ("subfinder", "dnsx", "cdncheck")},
            "counts": {
                "names": counts["name"],
                "resolved": sum(record.get("resolved", False) for record in records),
                "wildcard": sum(record.get("wildcard", False) for record in records),
                "addresses": counts["address"],
                "edges": sum(record.get("edge") is not None for record in records),
                "reverse": counts["reverse"],
            },
        }


def _is_wildcard(said: Dict[str, List[str]], other: Optional[Dict[str, List[str]]]) -> bool:
    if other is None:
        return False
    addresses = {*said["a"], *said["aaaa"]}
    return bool(said["cname"] and said["cname"] == other["cname"]) or bool(addresses) and addresses <= {*other["a"], *other["aaaa"]}


class Scan(Work):
    top = TOP

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.addresses = _addresses(self.body["targets"], self.body.get("exclude", []))
        self.chunks = [
            (family, addresses[at : at + CHUNK]) for family, addresses in self.addresses.items() for at in range(0, len(addresses), CHUNK)
        ]
        self.units = len(self.chunks)
        self.covers = {
            "top_ports": self.top,
            "must_not_miss": MUST_NOT_MISS | set(self.body.get("extra_ports", [])),
            "all_ports": EVERY,
            "udp": UDP,
        }

    # --- one host

    def _pass(self, host: Host, name: str, family: int, ports: Iterable[int], states: Dict[int, str]) -> Dict[str, Any]:
        """What a pass says about a host. ``states``: those of its ports that aren't like the rest."""
        if host.missing or (host.no_route and family == 6):
            return {"state": "no_route" if not host.missing else "missing"}
        if name in host.timeout:
            return {"state": "timed_out"}
        counts = Counter(states.get(number, host.rest) for number in ports)
        entry: Dict[str, Any] = {"state": "done", "port_states": dict(counts)}
        if name in self.net.send_errors:
            entry["degraded"] = True
        return entry

    def _host(self, address: Any, family: int) -> Dict[str, Any]:
        host = self.net.hosts.get(str(address), _NOBODY)
        profile = self.body["profile"]
        transport = "udp" if profile == "udp" else "tcp"
        its = getattr(host, transport)
        passes, found_by = {}, defaultdict(list)
        for name in PASSES[profile]:
            passes[name] = self._pass(host, name, family, self.covers[name], dict.fromkeys(its, "open"))
            if passes[name]["state"] == "done":
                for number in its:
                    if number in self.covers[name]:
                        found_by[number].append(name)
        enrichment = None
        if profile != "udp":
            enrichment = self._enrich(host, family, sorted(found_by), passes)
        scripts = UDP_SCRIPTS if profile == "udp" else TLS_SCRIPTS if "tls" in passes and passes["tls"]["state"] == "done" else ()
        ports = [
            {
                "protocol": transport,
                "port": number,
                "state": "open",
                "reason": "udp-response" if transport == "udp" else "syn-ack",
                "found_by": names,
                "connect_state": its[number]["connect_state"] if enrichment == "done" else None,
                "service": self._service(its[number]) if profile == "udp" or enrichment == "done" else None,
                "scripts": self._scripts(its[number], transport, enrichment == "done", scripts),
            }
            for number, names in sorted(found_by.items())
        ]
        seen = {entry["state"] for entry in passes.values()}
        state = next((said for wanted, said in _HOST_STATES if wanted in seen), "missing")
        return {
            "type": "host",
            "address": str(address),
            "family": family,
            "state": state,
            "passes": passes,
            "enrichment": enrichment,
            "ports": ports,
            "host_scripts": _script_records(host.host_scripts) if enrichment == "done" else [],
        }

    def _enrich(self, host: Host, family: int, ports: List[int], passes: Dict[str, Any]) -> str:
        if not ports:
            return "not_needed"
        if len(ports) > MAX_ENRICHED:
            return "skipped_too_many_ports"
        if "services" in self.net.failing:
            passes["services"] = {"state": "failed"}
            return "failed"
        states = {number: host.tcp[number]["connect_state"] for number in ports}
        passes["services"] = self._pass(host, "services", family, ports, states)
        if passes["services"]["state"] != "done":
            return passes["services"]["state"]
        over_tls = [number for number in ports if _speaks_tls(host.tcp[number])]
        if over_tls and "tls" in self.net.failing:
            passes["tls"] = {"state": "failed"}
        elif over_tls:
            passes["tls"] = self._pass(host, "tls", family, over_tls, states)
        return "done"

    @staticmethod
    def _service(found: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return {key: value for key, value in found["service"].items() if value} if found["service"] else None

    def _scripts(self, found: Dict[str, Any], transport: str, enriched: bool, extra: Sequence[str]) -> List[Dict[str, Any]]:
        ciphers = self.body.get("options", {}).get("ssl_enum_ciphers")

        def ran(script: str) -> bool:
            if transport == "udp":
                return script in UDP_SCRIPTS
            if script in TLS_SCRIPTS:
                return script in extra and _speaks_tls(found) and (script != CIPHERS or bool(ciphers))
            return enriched

        return _script_records({script: said for script, said in found["scripts"].items() if ran(script)})

    # --- the job

    def records(self, done: int) -> List[Dict[str, Any]]:
        hosts = [self._host(address, family) for family, chunk in self.chunks[:done] for address in chunk]
        self.warnings.clear()
        crowded = sum(host["enrichment"] == "skipped_too_many_ports" for host in hosts)
        failed = Counter(name for _, _, processes in self._processes(hosts) for name in processes if name in self.net.failing)
        self.warnings.update(
            {"too_many_open_ports": crowded, **{f"{name}_pass_failed_nmap_failed": count for name, count in failed.items()}},
        )
        return hosts

    def _processes(self, hosts: List[Dict[str, Any]]) -> List[Tuple[int, int, List[str]]]:
        """The enrichment processes of each chunk: hosts go together when they have the same ports."""
        found = []
        for index, (family, chunk) in enumerate(self.chunks):
            names = {str(address) for address in chunk}
            groups = defaultdict(set)
            for host in hosts:
                if host["address"] in names and "services" in host["passes"]:
                    groups["services"].add(tuple(entry["port"] for entry in host["ports"]))
                    if "tls" in host["passes"]:
                        groups["tls"].add(tuple(entry["port"] for entry in host["ports"] if _speaks_tls(entry)))
            found.append((index, family, [name for name, sets in groups.items() for _ in sets]))
        return found

    def details(self, done: int, times: Times) -> Dict[str, Any]:
        hosts = self.records(done)
        states = Counter(_COUNTED_AS[host["state"]] for host in hosts)
        groups = [
            {
                "family": family,
                "targets": [str(network) for network in ipaddress.collapse_addresses(map(ipaddress.ip_network, chunk))],
                "started_at": stamp(times.at(index, self.units)),
                "finished_at": stamp(times.at(index + 1, self.units)) if index < done else None,
            }
            for index, (family, chunk) in enumerate(self.chunks[: done + 1])
        ]
        sources = {f"ipv{family}": "10.0.0.5" if family == 4 else "2001:db8:ffff::5" for family in (4, 6) if self.addresses[family]}
        given = _addresses(self.body["targets"])
        return {
            "nmap": {"version": NMAP, "raw_mode": "capability", "versions_seen": [NMAP]},
            "source": {**sources, "declared": self.scanner},
            "targets": {
                "ipv4": len(self.addresses[4]),
                "ipv6": len(self.addresses[6]),
                "excluded": sum(map(len, given.values())) - sum(map(len, self.addresses.values())),
            },
            "rate": min(150, self.body.get("options", {}).get("max_rate", 150)),
            "user_agent": USER_AGENT,
            "chunks": {"total": self.units, "done": done},
            "groups": groups,
            "passes": self._passes(hosts, done),
            "counts": {
                **{name: states[name] for name in _COUNTED_AS.values()},
                "open_ports": sum(len(host["ports"]) for host in hosts),
            },
        }

    def _passes(self, hosts: List[Dict[str, Any]], done: int) -> List[Dict[str, Any]]:
        processes = Counter()
        for _, family, names in self._processes(hosts):
            processes.update((name, family) for name in names)
        for family, _ in self.chunks[:done]:
            processes.update((name, family) for name in PASSES[self.body["profile"]])
        found: Dict[Tuple[str, int], Dict[str, Any]] = {}
        for host in hosts:
            for name, entry in host["passes"].items():
                if entry["state"] == "failed":
                    continue
                ports = self.covers.get(name) or [said["port"] for said in host["ports"] if name == "services" or _speaks_tls(said)]
                summary = found.setdefault(
                    (name, host["family"]),
                    {
                        "name": name,
                        "family": host["family"],
                        "protocol": "udp" if name == "udp" else "tcp",
                        "arguments": ["-Pn", "-n"],
                        "ports": listed(ports),
                        "processes": processes[(name, host["family"])],
                        **dict.fromkeys(("hosts", "timed_out_hosts", "no_route_hosts"), 0),
                        "send_errors": processes[(name, host["family"])] if name in self.net.send_errors else 0,
                        "elapsed_seconds": 1.5 * processes[(name, host["family"])],
                    },
                )
                summary["hosts"] += 1
                summary["timed_out_hosts"] += entry["state"] == "timed_out"
                summary["no_route_hosts"] += entry["state"] == "no_route"
        return list(found.values())


def _speaks_tls(found: Dict[str, Any]) -> bool:
    service = found["service"] or {}
    return service.get("tunnel") == "ssl" or service.get("name") == "ms-wbt-server"


def _script_records(scripts: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    records = []
    for script, said in scripts.items():
        outcome = said.get("outcome") or ("output" if said.get("output") or said.get("data") else "empty")
        records.append({"id": script, "outcome": outcome, **{key: said[key] for key in ("reason", "output", "data") if said.get(key)}})
    return records


class Probe(Work):
    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.groups: Dict[Tuple[str, ...], List[str]] = defaultdict(list)
        for target in self.body["targets"]:
            self.groups[tuple(sorted(target["addresses"]))].append(target["name"])

    @property
    def units(self) -> int:
        return len(self._parts())

    def _parts(self) -> List[List[Dict[str, Any]]]:
        """The records, by the unit that writes them."""
        parts = []
        if self.body["http_ports"]:
            names = {target["name"]: None for target in self.body["targets"]}
            elsewhere = self._led_elsewhere()
            parts.append(self._web({name: None for name in names if name not in elsewhere}))
            if elsewhere:
                parts.append(self._web(elsewhere))
        if self.body["tls_ports"]:
            parts += [self._tls(addresses, names) for addresses, names in self.groups.items()]
        return parts

    def _led_elsewhere(self) -> Dict[str, str]:
        """The names that lead httpx to an address it may not connect to, each with the one it is told then."""
        allowed = {address for target in self.body["targets"] for address in target["addresses"]}
        leading = {name for (name, _), page in self.net.sites.items() if "address" in page and page["address"] not in allowed}
        return {target["name"]: target["addresses"][0] for target in reversed(self.body["targets"]) if target["name"] in leading}

    def _web(self, names: Dict[str, Optional[str]]) -> List[Dict[str, Any]]:
        """What httpx gets by these names, at the address it is told or the one the name leads it to."""
        answered, failed = [], []
        for name, told in sorted(names.items()):
            for number in self.body["http_ports"]:
                page = self.net.sites.get((name, number)) or {"status": "refused"}
                there = "address" in page and (page.get("anywhere") or told in (None, page["address"]))
                status = page.get("status", "ok" if there else "refused")
                record = {
                    **{"type": "web", "name": name, "address": None, "port": number, "scheme": None, "status": status},
                    **dict.fromkeys(("status_code", "title", "server", "content_type", "content_length", "location")),
                    **{"technologies": [], "cname": [], "cdn": None, "body_sha256": None, "header_sha256": None, "certificate": None},
                }
                if status == "ok":
                    record.update({key: value for key, value in page.items() if key in record})
                    record["address"] = told or page["address"]
                    record["certificate"] = page["certificate"].probe() if page.get("certificate") else None
                    answered.append(record)
                else:
                    if status not in ("not_allowed", "no_address", "no_answer"):
                        record["scheme"] = "https"
                    failed.append(record)
        return answered + failed

    def _tls(self, addresses: Tuple[str, ...], names: List[str]) -> List[Dict[str, Any]]:
        records = []
        for address in addresses:
            for number in self.body["tls_ports"]:
                for name in sorted(set(names)):
                    said = self.net.tls.get((address, number, name)) or {"status": "closed"}
                    record = {"type": "tls", "name": name, "address": address, "port": number, "status": said.get("status", "ok")}
                    cert = said.get("certificate")
                    more = {"version": said.get("version"), "cipher": said.get("cipher"), "certificate": cert.probe() if cert else None}
                    records.append({**record, **more})
        return records

    def records(self, done: int) -> List[Dict[str, Any]]:
        return [record for part in self._parts()[:done] for record in part]

    def details(self, done: int, times: Times) -> Dict[str, Any]:
        counts = Counter(
            key
            for record in self.records(done)
            for key in ([record["type"], f"{record['type']}_ok"] if record["status"] == "ok" else [record["type"]])
        )
        return {
            "source": {"declared": self.scanner},
            "user_agent": USER_AGENT,
            "tools": {tool: "1.0.0" for tool in ("httpx", "tlsx")},
            "counts": {name: counts[name] for name in ("web", "web_ok", "tls", "tls_ok")},
        }


KINDS = {"discover": Discovery, "scan": Scan, "probe": Probe}


# --- the runner -----------------------------------------------------------------------------------------


class Ending(NamedTuple):
    """How a job ends that doesn't just finish. ``done``: how many of its units a partial one keeps."""

    status: str
    code: Optional[str] = None
    done: int = 1


@dataclass
class Job:
    id: str
    body: Dict[str, Any]
    work: Work
    times: Times
    timeout: int
    ending: Ending

    @cached_property
    def result(self) -> List[Dict[str, Any]]:
        """Its lines, for the internet as it was when they were first asked for."""
        done = self.work.units if self.ending.status == "completed" else self.ending.done
        records = self.work.records(done)
        details = self.work.details(done, self.times)
        summary = {
            "schema": SCHEMA,
            "type": "summary",
            "job_id": self.id,
            "kind": self.body["kind"],
            "profile": self.body.get("profile"),
            "status": self.ending.status,
            "runner_version": VERSION,
            "started_at": stamp(self.times.start),
            "finished_at": stamp(self.times.end),
            "records": len(records),
            "warnings": [{"code": code, "count": count} for code, count in sorted(self.work.warnings.items()) if count],
            "error": {"code": self.ending.code, "message": self.ending.code} if self.ending.code else None,
            **details,
        }
        return [summary, *records]


class FakeRunner:
    """``httpx.MockTransport(FakeRunner(net, clock))``. ``clock()`` is the time as CoPilot has it."""

    def __init__(self, net: Net, clock: Callable[[], datetime]) -> None:
        self.net = net
        self.clock = clock
        #: Called for every request, whatever becomes of it.
        self.check: Callable[[], None] = lambda: None
        self.jobs: Dict[str, Job] = {}
        #: Every request as ``(method, path)``, and the body of every job that was started.
        self.asked: List[Tuple[str, str]] = []
        self.sent: List[Dict[str, Any]] = []
        self.max_concurrent = 2
        self.max_jobs = 50
        self.version = VERSION
        self.schema = SCHEMA
        self.scanner = [SCANNER]
        #: How long a job takes, by kind, or by profile for some scans.
        self.takes = {"discover": timedelta(minutes=2), "scan": timedelta(minutes=10), "probe": timedelta(minutes=2)}
        #: How the next jobs of a kind end, the first one first. None: as they should.
        self.endings: Dict[str, List[Optional[Ending]]] = defaultdict(list)
        #: How far its clock is ahead of CoPilot's.
        self.ahead = timedelta()
        #: Whether it can be reached at all, and an answer (or an exception) to give instead of its own.
        self.down = False
        self.instead: Optional[Callable[[httpx.Request], Any]] = None

    # --- for the tests

    def bodies(self, kind: str) -> List[Dict[str, Any]]:
        return [body for body in self.sent if body["kind"] == kind]

    def addresses_scanned(self) -> Set[str]:
        """Every address a port scan was ever asked for."""
        found: Set[str] = set()
        for body in self.bodies("scan"):
            for addresses in _addresses(body["targets"], body.get("exclude", [])).values():
                found.update(map(str, addresses))
        return found

    def restart(self) -> None:
        self.jobs.clear()

    def running(self) -> List[Job]:
        return [job for job in self.jobs.values() if self._now() < job.times.end]

    # --- its API

    def _now(self) -> datetime:
        return self.clock() + self.ahead

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.check()
        self.asked.append((request.method, request.url.path))
        if self.down:
            raise httpx.ConnectError("unreachable")
        instead = self.instead(request) if self.instead else None
        if isinstance(instead, Exception):
            raise instead
        return instead or self._answer(request)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return refusal(401, "unauthorized")
        path = request.url.path
        if (request.method, path) == ("GET", "/v1/health"):
            return httpx.Response(200, json=self._health())
        if (request.method, path) == ("POST", "/v1/jobs"):
            return self._start(json.loads(request.content))
        job = self.jobs.get(path.split("/")[3])
        if job is None:
            return refusal(404, "not_found")
        if request.method == "DELETE":
            del self.jobs[job.id]
            return httpx.Response(204)
        if not path.endswith("/result"):
            return httpx.Response(200, json=self._public(job))
        if self._now() < job.times.end or job.ending.status not in ("completed", "partial"):
            return refusal(409, "not_ready")
        lines = "".join(json.dumps(record) + "\n" for record in job.result)
        return httpx.Response(200, content=lines.encode(), headers={"content-type": "application/x-ndjson"})

    def _health(self) -> Dict[str, Any]:
        return {
            "status": "ok",
            "runner_version": self.version,
            "schema": self.schema,
            "nmap": {"version": NMAP, "raw_mode": "capability"},
            "tools": {tool: "1.0.0" for tool in TOOLS},
            "warnings": [],
            "profiles": list(PROFILES),
            "packet_budget": 300,
            "max_concurrent": self.max_concurrent,
            "process_rate": 300 // self.max_concurrent,
            "running": len(self.running()),
            "jobs": len(self.jobs),
            "user_agent": USER_AGENT,
            "public_addresses": self.scanner,
            "resolvers": [],
            "sources": {"default": list(DEFAULT_SOURCES), "opt_in": list(OPT_IN_SOURCES)},
        }

    def _start(self, body: Dict[str, Any]) -> httpx.Response:
        if len(self.running()) >= self.max_concurrent:
            return refusal(429, "busy")
        if len(self.jobs) >= self.max_jobs:
            return refusal(429, "too_many_jobs")
        work = KINDS[body["kind"]](self.net, body, self.scanner)
        ending = (self.endings[body["kind"]].pop(0) if self.endings[body["kind"]] else None) or Ending("completed")
        now, takes = self._now(), self.takes.get(body.get("profile")) or self.takes[body["kind"]]
        timeout = timedelta(seconds=body.get("options", {}).get("timeout_seconds", 86400))
        if takes > timeout and ending.status == "completed":
            done = int(work.units * (timeout / takes))
            ending, takes = Ending("partial" if done else "failed", "timeout", done), timeout
        job = Job(uuid4().hex, body, work, Times(now, now + takes), int(timeout.total_seconds()), ending)
        self.jobs[job.id] = job
        self.sent.append(body)
        return httpx.Response(202, json=self._public(job))

    def _public(self, job: Job) -> Dict[str, Any]:
        ended = self._now() >= job.times.end
        code = job.ending.code if ended else None
        return {
            "job_id": job.id,
            "kind": job.body["kind"],
            "profile": job.body.get("profile"),
            "status": job.ending.status if ended else "running",
            "created_at": stamp(job.times.start),
            "started_at": stamp(job.times.start),
            "finished_at": stamp(job.times.end) if ended else None,
            "timeout_seconds": job.timeout,
            "progress": None if ended else {"step": "dns" if job.body["kind"] == "discover" else "services"},
            "records": len(job.result) - 1 if ended else 0,
            "warnings": job.result[0]["warnings"] if ended else [],
            "error": {"code": code, "message": code} if code else None,
        }


def refusal(status: int, code: str, *fields: Dict[str, str]) -> httpx.Response:
    return httpx.Response(status, json={"detail": code, "code": code, **({"fields": list(fields)} if fields else {})})
