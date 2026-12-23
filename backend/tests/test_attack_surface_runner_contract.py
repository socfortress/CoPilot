"""CoPilot and copilot-easm agree (#1468): what the backend sends, the runner takes; what the runner
answers and writes, the backend reads.

The runner's own code is imported from ``easm-runner/``: its rules for public space, targets and
names, its request models and limits, its codes, and its HTTP API, served here in this process with
jobs that write records instead of running Nmap and ProjectDiscovery's tools. A change on either side
that breaks the other fails here, without a container or a network.

The last part holds the runner of the other attack surface tests (``attack_surface_runner.py``) to the
real one: both scan the same made-up internet, and have to write the same records.

Addresses are documentation ones, which the served runner treats as public as its own tests do (the
real rule still refuses them), and the limit checks add 10.0.0.0/8 to that list, since a /24 holds
too few addresses to reach a limit. Real public addresses appear only as vectors of the public-space
rule, which compares the two sides' code and sends nothing.
"""

import asyncio
import base64
import importlib
import importlib.util
import inspect
import ipaddress
import json
import random
import string
import struct
import sys
import types
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

import httpx
import pytest
from pydantic import ValidationError

from app.attack_surface.services import runner_client
from app.attack_surface.services.runner_client import RunnerClient
from app.attack_surface.services.runner_client import RunnerError
from app.attack_surface.utils import addresses
from app.attack_surface.utils import jobs
from app.attack_surface.utils import names
from app.customer_knowledge.services.domains import DomainProblem
from tests import attack_surface_runner as fake

RUNNER_DIR = Path(__file__).resolve().parents[2] / "easm-runner"
pytestmark = pytest.mark.skipif(not (RUNNER_DIR / "runner" / "models.py").exists(), reason="easm-runner/ isn't in this checkout")

MODULES = ("addresses", "errors", "jobs", "layout", "main", "models", "names", "profiles", "settings", "sources", "toolchain")
TOKEN = "e" * 40
DOCUMENTATION = ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")


def _defusedxml_stand_in() -> dict:
    """The runner reads Nmap's XML with defusedxml, which CoPilot doesn't install. The only XML read here
    is this test's own."""
    package = types.ModuleType("defusedxml")
    element_tree = types.ModuleType("defusedxml.ElementTree")
    package.DefusedXmlException = type("DefusedXmlException", (ValueError,), {})
    package.ElementTree = element_tree
    element_tree.ParseError = ElementTree.ParseError
    element_tree.fromstring = ElementTree.fromstring
    return {"defusedxml": package, "defusedxml.ElementTree": element_tree}


def _runner_modules() -> list:
    return [name for name in sys.modules if name == "runner" or name.startswith("runner.")]


@pytest.fixture(scope="module")
def easm():
    # prowler-runner/ is a package named ``runner`` too: set aside whatever was imported under that name.
    set_aside = {name: sys.modules.pop(name) for name in _runner_modules()}
    stand_ins = {} if importlib.util.find_spec("defusedxml") else _defusedxml_stand_in()
    sys.modules.update(stand_ins)
    sys.path.insert(0, str(RUNNER_DIR))
    try:
        yield SimpleNamespace(
            package=importlib.import_module("runner"),
            **{name: importlib.import_module(f"runner.{name}") for name in MODULES},
        )
    finally:
        sys.path.remove(str(RUNNER_DIR))
        for name in _runner_modules():
            del sys.modules[name]
        for name in stand_ins:
            sys.modules.pop(name, None)
        sys.modules.update(set_aside)


def runner_settings(easm, tmp_path, **changes):
    values = {
        "token": TOKEN,
        "nmap_cmd": ("nmap",),
        "nmap_raw_cmd": ("nmap-raw",),
        "tool_cmds": {tool: (tool,) for tool in easm.settings.PD_TOOLS},
        "tools_manifest": tmp_path / "tools.json",
        "work_dir": tmp_path / "work",
        "max_concurrent": 2,
        "packet_budget": 300,
        "scan_timeout": 600,
        "discover_timeout": 600,
        "probe_timeout": 600,
        "job_ttl": 3600,
        "max_jobs": 50,
        "user_agent": easm.settings.DEFAULT_USER_AGENT,
        "public_addresses": ("203.0.113.250",),
        "resolvers": (),
        "test_public_networks": DOCUMENTATION,
    }
    values.update(changes)
    return easm.settings.Settings(**values)


def runner_toolchain(easm, settings, warnings=()):
    return easm.toolchain.Toolchain(
        nmap_cmd=settings.nmap_cmd,
        nmap_raw_cmd=settings.nmap_raw_cmd,
        nmap_version="7.993",
        raw_mode="capability",
        tools=dict(settings.tool_cmds),
        tool_versions={tool: "1.0.0" for tool in easm.settings.PD_TOOLS},
        warnings=tuple(warnings),
    )


def admitted(easm, manager, body) -> bool:
    """Whether the runner takes ``body``: its model, then its admission (public space and counts)."""
    try:
        payload = easm.models.JobPayload.model_validate(body)
    except ValidationError:
        return False
    try:
        manager.check(payload.root)
    except easm.errors.RunnerError:
        return False
    return True


# --- The public-space, target and name rules ------------------------------------------------------


def _random_networks(rng: random.Random, version: int, count: int, prefixes=None) -> list:
    kind, bits = (ipaddress.IPv4Network, 32) if version == 4 else (ipaddress.IPv6Network, 128)
    return [kind((rng.getrandbits(bits), rng.choice(prefixes) if prefixes else rng.randint(0, bits)), strict=False) for _ in range(count)]


def _edges(networks) -> list:
    """Each block, the blocks around it, its halves, and the addresses at and beside its ends."""
    found = []
    for network in networks:
        found.append(network)
        found.extend(network.supernet(new_prefix=max(network.prefixlen - step, 0)) for step in (1, 2, 8))
        if network.prefixlen < network.max_prefixlen:
            found.extend(network.subnets(prefixlen_diff=1))
        bits = network.max_prefixlen
        for value in (
            int(network.network_address) - 1,
            int(network.network_address),
            int(network.broadcast_address),
            int(network.broadcast_address) + 1,
        ):
            if 0 <= value < 2**bits:
                found.append(type(network)((value, bits)))
    return found


PUBLIC_VECTORS = [
    "8.8.8.8/32",
    "1.1.1.0/24",
    "192.0.0.0/16",
    "198.0.0.0/8",
    "172.0.0.0/8",
    "100.0.0.0/8",
    "2606:4700::/32",
    "::ffff:8.8.8.8/128",
    "64:ff9b::808:808/128",
    "2002:808:808::/48",
    "2001::/32",
    "ff02::1/128",
    "0.0.0.0/0",
    "::/0",
]


def test_the_public_space_rule_is_the_runners(easm):
    assert addresses.NEVER_PUBLIC == easm.addresses.NEVER_PUBLIC
    rng = random.Random(1468)
    candidates = [ipaddress.ip_network(text) for text in PUBLIC_VECTORS + list(DOCUMENTATION)]
    candidates += _edges(addresses.NEVER_PUBLIC)
    candidates += _random_networks(rng, 4, 4000) + _random_networks(rng, 6, 4000)
    for network in candidates:
        assert addresses.is_public(network) == easm.addresses.is_public(network), network
    # Documentation space is never public to either side; the served runner below is told otherwise.
    assert not any(easm.addresses.is_public(ipaddress.ip_network(text)) for text in DOCUMENTATION)


def test_a_seed_range_copilot_scans_is_a_target_the_runner_takes(easm, tmp_path):
    manager = easm.jobs.JobManager(runner_settings(easm, tmp_path, test_public_networks=()))
    rng = random.Random(14681)
    candidates = _random_networks(rng, 4, 3000) + _random_networks(rng, 6, 1000, prefixes=(128,)) + _edges(addresses.NEVER_PUBLIC)
    stored_count = {4: 0, 6: 0}
    for network in candidates:
        if not addresses.is_scan_target(network):
            continue  # an IPv6 range: the next test
        text = str(network)
        try:
            stored = addresses.checked_seed_range(text)
        except addresses.AddressProblem:
            stored = None
        # The runner takes exactly what CoPilot stores, and refuses what CoPilot refuses.
        assert admitted(easm, manager, {"kind": "scan", "profile": "daily", "targets": [text]}) == (stored is not None), text
        if stored is not None:
            stored_count[network.version] += 1
            assert stored == text
            assert easm.addresses.check_public(easm.addresses.scan_target(stored)) == network
            assert admitted(easm, manager, jobs.scan_job("daily", [stored])), stored
    assert stored_count[4] > 1000 and stored_count[6] > 500


def test_an_ipv6_seed_range_only_attributes_addresses_since_the_runner_never_sweeps_one(easm):
    stored = addresses.checked_seed_range("2606:4700::/48")
    assert stored == "2606:4700::/48" and not addresses.is_scan_target(ipaddress.ip_network(stored))
    with pytest.raises(easm.addresses.TargetProblem) as problem:
        easm.addresses.scan_target(stored)
    assert problem.value.code == "ipv6_range"
    with pytest.raises(ValueError):
        jobs.scan_job("daily", [stored])


def test_addresses_are_counted_as_the_runner_counts_them(easm):
    rng = random.Random(14682)
    pool = [ipaddress.ip_network(text) for text in DOCUMENTATION]
    for _ in range(500):
        networks, holes = [], []
        for bucket, count in ((networks, rng.randint(0, 6)), (holes, rng.randint(0, 6))):
            for _ in range(count):
                base = rng.choice(pool)
                prefix = rng.randint(base.prefixlen, base.max_prefixlen)
                if base.version == 6:
                    prefix = rng.choice((prefix, 128, 120, 112))
                offset = rng.getrandbits(base.max_prefixlen - base.prefixlen)
                bucket.append(type(base)((int(base.network_address) + offset, prefix), strict=False))
        if rng.random() < 0.05:
            holes.append(ipaddress.ip_network(rng.choice(("0.0.0.0/0", "::/0"))))
        plan = easm.addresses.Plan(networks, holes)
        assert addresses.address_count(networks, holes) == {4: plan.count(4), 6: plan.count(6)}


def test_exclusions_and_reverse_lookups_are_read_as_the_runner_reads_them(easm):
    for text in ("203.0.113.8/32", "203.0.113.0/24", "10.0.0.0/8", "0.0.0.0/0", "2001:db8::/32", "::1/128"):
        assert addresses.checked_exclusion(text) == text
        assert str(easm.addresses.exclusion(text)) == text
    assert addresses.checked_exclusion(" 203.0.113.7/24 ") == str(easm.addresses.exclusion("203.0.113.7/24")) == "203.0.113.0/24"
    for text in ("203.0.112.0/20", "203.0.113.8/32", "2001:db8::8/128"):
        assert jobs.discover_job(reverse=[text])["reverse"] == [text]
        assert str(easm.addresses.scan_target(text, min_ipv4_prefix=easm.addresses.MIN_REVERSE_PREFIX)) == text


NAME_VECTORS = [
    "example.com",
    "Example.COM.",
    " www.example.com ",
    "a.b.c.example.co.uk",
    "xn--bcher-kva.example",
    "bücher.example",
    "*.example.com",
    "_sip._tcp.example.com",
    "example",
    "example.c0m",
    "-bad.example.com",
    "bad-.example.com",
    "ex--ample.com",
    "a..example.com",
    ".example.com",
    "203.0.113.8",
    "a" * 63 + ".example",
    "a" * 64 + ".example",
    ".".join(["a" * 61] * 4) + ".com",
    "example.xn--p1ai",
    "example.xn--",
    "",
    "   ",
    None,
    42,
]


def test_names_are_read_as_the_runner_reads_them(easm):
    assert names.NAME.pattern == easm.names.NAME.pattern
    rng = random.Random(14683)
    alphabet = string.ascii_lowercase + string.ascii_uppercase[:3] + string.digits + "-._*" + "é"
    candidates = NAME_VECTORS + [
        "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 24))) + rng.choice(("", ".", ".com", ".xn--p1ai")) for _ in range(3000)
    ]
    for value in candidates:
        assert names.normalize(value) == easm.names.normalize(value), value
    for name, domain in (
        ("example.com", "example.com"),
        ("www.example.com", "example.com"),
        ("wwwexample.com", "example.com"),
        ("example.com", "www.example.com"),
    ):
        assert names.under(name, domain) == easm.names.under(name, domain)


def test_a_seed_domain_is_a_name_the_runner_takes(easm):
    for value in NAME_VECTORS + ["vpn.Example.org.", "例え.テスト", "mail.example.net"]:
        try:
            stored = names.checked_seed_domain(value)
        except DomainProblem:
            continue
        assert easm.names.normalize(stored) == stored, value


# --- Limits and vocabularies ----------------------------------------------------------------------


def _bounds(model, name) -> dict:
    found = {}
    for item in model.model_fields[name].metadata:
        for attribute in ("ge", "le", "min_length", "max_length"):
            if getattr(item, attribute, None) is not None:
                found[attribute] = getattr(item, attribute)
    return found


def test_the_limits_are_the_runners(easm):
    models = easm.models
    assert (jobs.MAX_SCAN_TARGETS, jobs.MAX_EXTRA_PORTS) == (models.MAX_SCAN_TARGETS, models.MAX_EXTRA_PORTS)
    assert (jobs.MAX_DOMAINS, jobs.MAX_NAMES, jobs.MAX_REVERSE) == (models.MAX_DOMAINS, models.MAX_NAMES, models.MAX_REVERSE)
    assert (jobs.MAX_PROBE_TARGETS, jobs.MAX_PROBE_PORTS) == (models.MAX_PROBE_TARGETS, models.MAX_PROBE_PORTS)
    assert (jobs.MAX_IPV4_ADDRESSES, jobs.MAX_IPV6_ADDRESSES) == (easm.jobs.MAX_IPV4_ADDRESSES, easm.jobs.MAX_IPV6_ADDRESSES)
    assert jobs.MAX_REVERSE_ADDRESSES == easm.jobs.MAX_REVERSE_ADDRESSES
    assert jobs.MIN_SCAN_PREFIX == addresses.WIDEST_SEED_PREFIX[4] == easm.addresses.MIN_IPV4_PREFIX
    assert jobs.MIN_REVERSE_PREFIX == easm.addresses.MIN_REVERSE_PREFIX
    assert _bounds(models.ProbeTarget, "addresses") == {"min_length": 1, "max_length": jobs.MAX_PROBE_ADDRESSES}
    assert _bounds(models.ScanOptions, "timeout_seconds") == dict(zip(("ge", "le"), jobs.SCAN_TIMEOUT))
    assert _bounds(models.ScanOptions, "max_rate") == dict(zip(("ge", "le"), jobs.MAX_RATE))
    assert _bounds(models.DiscoverOptions, "timeout_seconds") == dict(zip(("ge", "le"), jobs.DISCOVER_TIMEOUT))
    assert _bounds(models.DiscoverOptions, "max_names") == dict(zip(("ge", "le"), jobs.MAX_NAMES_OPTION))
    assert _bounds(models.ProbeOptions, "timeout_seconds") == dict(zip(("ge", "le"), jobs.PROBE_TIMEOUT))


def test_the_vocabularies_are_the_runners(easm):
    assert (jobs.KINDS, jobs.PROFILES, runner_client.SCHEMA) == (easm.package.KINDS, easm.package.PROFILES, easm.package.SCHEMA)
    assert (jobs.DEFAULT_SOURCES, jobs.OPT_IN_SOURCES) == (easm.sources.DEFAULT_SOURCES, easm.sources.OPT_IN_SOURCES)
    assert runner_client.JOB_STATUSES == tuple(status.value for status in easm.jobs.JobStatus)
    assert runner_client.RESULT_STATUSES == tuple(status.value for status in easm.jobs.WITH_RESULT)
    assert runner_client.JOB_ID.pattern == easm.layout.JOB_ID.pattern
    assert runner_client.MIN_TOKEN_LENGTH == easm.settings.MIN_TOKEN_LENGTH
    assert runner_client.USER_AGENT.pattern == easm.settings.USER_AGENT.pattern
    assert runner_client.TOOLS == easm.settings.PD_TOOLS
    assert runner_client.TIMESTAMP.match(easm.jobs.iso(datetime.now(timezone.utc)))
    # Every code the runner answers with is one CoPilot knows, as a refusal or as how a job ended.
    assert set(easm.errors.MESSAGES) == set(runner_client.REQUEST_CODES) | set(runner_client.JOB_ERRORS)
    assert not set(runner_client.REQUEST_CODES) & set(runner_client.JOB_ERRORS)


def test_the_runners_raw_socket_modes_and_health_warnings_are_known(easm):
    toolchain = easm.toolchain
    net_raw = f"{1 << toolchain.CAP_NET_RAW:016x}"
    root, _ = toolchain.raw_socket_command(("nmap",), ("nmap-raw",), euid=0, status_text=f"CapEff:\t{net_raw}\n")
    capability, _ = toolchain.raw_socket_command(
        ("nmap",),
        ("nmap-raw",),
        euid=10001,
        status_text=f"CapBnd:\t{net_raw}\nNoNewPrivs:\t0\n",
        read_xattr=lambda _path: struct.pack("<IIIII", 0x02000000 | toolchain.VFS_CAP_FLAGS_EFFECTIVE, 1 << toolchain.CAP_NET_RAW, 0, 0, 0),
        executable=lambda _path: True,
    )
    assert {root, capability} == set(runner_client.RAW_MODES)
    oldest = min(toolchain.TESTED_NMAP_VERSIONS, key=toolchain.version_number)
    assert all(toolchain.version_warning(version) is None for version in toolchain.TESTED_NMAP_VERSIONS)
    found = {toolchain.version_warning("7.80"), toolchain.version_warning("9.10"), toolchain.version_warning(oldest + "1")}
    found.add("plain_nmap_has_capabilities" if '"plain_nmap_has_capabilities"' in inspect.getsource(toolchain.detect) else None)
    assert found == set(runner_client.HEALTH_WARNINGS)


# --- Job bodies -----------------------------------------------------------------------------------

BODIES = {
    "daily scan": lambda: jobs.scan_job("daily", ["203.0.113.0/24", "198.51.100.8/32", "2001:db8::8/128"]),
    "daily scan, every option": lambda: jobs.scan_job(
        "daily",
        ["203.0.113.0/24"],
        ["203.0.113.8/32", "198.51.100.0/24"],
        [8834, 22],
        timeout_seconds=3600,
        max_rate=100,
        ssl_enum_ciphers=True,
    ),
    "weekly scan": lambda: jobs.scan_job("weekly", ["192.0.2.0/24"], timeout_seconds=604800),
    "udp scan": lambda: jobs.scan_job("udp", ["2001:db8::53/128"], max_rate=1),
    "discovery of domains": lambda: jobs.discover_job(domains=["example.com", "xn--bcher-kva.example"]),
    "discovery, every part": lambda: jobs.discover_job(
        domains=["example.com"],
        names=["vpn.example.com", "mail.example.net"],
        reverse=["203.0.113.0/24", "2001:db8::8/128"],
        timeout_seconds=60,
        sources=["crtsh", "rapiddns", "crtname"],
        max_names=50000,
    ),
    "discovery with no source": lambda: jobs.discover_job(names=["vpn.example.com"], sources=[]),
    "probe": lambda: jobs.probe_job([("www.example.com", ["203.0.113.8", "2001:db8::8"]), ("example.com", ["198.51.100.8"])]),
    "probe, TLS only": lambda: jobs.probe_job(
        [("www.example.com", ["203.0.113.8"])],
        http_ports=[],
        tls_ports=[8443, 443],
        timeout_seconds=86400,
    ),
}


@pytest.mark.parametrize("build", BODIES.values(), ids=BODIES.keys())
def test_every_body_the_builders_make_is_one_the_runner_takes_as_sent(easm, tmp_path, build):
    body = build()
    payload = easm.models.JobPayload.model_validate(body)
    # The runner changes nothing: every value is already in its form, once, in its order.
    assert payload.root.model_dump(mode="json", exclude_unset=True) == body
    easm.jobs.JobManager(runner_settings(easm, tmp_path)).check(payload.root)


def _hosts(count: int) -> list:
    return [f"10.0.{index // 256}.{index % 256}/32" for index in range(count)]


def _names(count: int) -> list:
    return [f"h{index}.example.com" for index in range(count)]


PORTS = {"http_ports": [80, 443], "tls_ports": [443]}
# For each limit: a body of n entries (the builders make it when they may), and the limit.
LIMITS = {
    "scan targets": (lambda n: {"kind": "scan", "profile": "weekly", "targets": _hosts(n)}, jobs.MAX_SCAN_TARGETS),
    "extra ports": (
        lambda n: {"kind": "scan", "profile": "daily", "targets": ["203.0.113.8/32"], "extra_ports": list(range(1, n + 1))},
        jobs.MAX_EXTRA_PORTS,
    ),
    "IPv4 addresses": (
        lambda n: {"kind": "scan", "profile": "weekly", "targets": ["10.0.0.0/16"] + [f"10.1.0.{index}/32" for index in range(n - 65536)]},
        jobs.MAX_IPV4_ADDRESSES,
    ),
    "domains": (lambda n: {"kind": "discover", "domains": _names(n)}, jobs.MAX_DOMAINS),
    "names": (lambda n: {"kind": "discover", "names": _names(n)}, jobs.MAX_NAMES),
    "reverse lookups": (lambda n: {"kind": "discover", "reverse": _hosts(n)}, jobs.MAX_REVERSE),
    "reverse addresses": (
        lambda n: {"kind": "discover", "reverse": ["10.0.0.0/20"] + [f"10.1.0.{index}/32" for index in range(n - 4096)]},
        jobs.MAX_REVERSE_ADDRESSES,
    ),
    "probed names": (
        lambda n: {"kind": "probe", "targets": [{"name": name, "addresses": ["203.0.113.8"]} for name in _names(n)], **PORTS},
        jobs.MAX_PROBE_TARGETS,
    ),
    "probed addresses": (
        lambda n: {
            "kind": "probe",
            "targets": [{"name": "www.example.com", "addresses": [f"203.0.113.{index}" for index in range(n)]}],
            **PORTS,
        },
        jobs.MAX_PROBE_ADDRESSES,
    ),
    "probed ports": (
        lambda n: {
            "kind": "probe",
            "targets": [{"name": "www.example.com", "addresses": ["203.0.113.8"]}],
            "http_ports": list(range(1, n + 1)),
            "tls_ports": [],
        },
        jobs.MAX_PROBE_PORTS,
    ),
}


def _build(body: dict) -> dict:
    """``body`` made by the builders, from the same values."""
    if body["kind"] == "scan":
        return jobs.scan_job(
            body["profile"],
            body["targets"],
            body.get("exclude", ()),
            body.get("extra_ports", ()),
            **body.get("options", {}),
        )
    if body["kind"] == "discover":
        return jobs.discover_job(body.get("domains", ()), body.get("names", ()), body.get("reverse", ()), **body.get("options", {}))
    probed = [(target["name"], target["addresses"]) for target in body["targets"]]
    return jobs.probe_job(probed, body.get("http_ports", (80, 443)), body.get("tls_ports", (443,)), **body.get("options", {}))


@pytest.mark.parametrize("make, limit", LIMITS.values(), ids=LIMITS.keys())
def test_the_builders_and_the_runner_stop_at_the_same_limit(easm, tmp_path, make, limit):
    manager = easm.jobs.JobManager(runner_settings(easm, tmp_path, test_public_networks=DOCUMENTATION + ("10.0.0.0/8",)))
    at_limit = make(limit)
    assert _build(at_limit) == at_limit
    assert admitted(easm, manager, at_limit)
    past = make(limit + 1)
    with pytest.raises(ValueError):
        _build(past)
    assert not admitted(easm, manager, past)


OPTIONS = {
    "scan timeout": ({"kind": "scan", "profile": "daily", "targets": ["203.0.113.8/32"]}, "timeout_seconds", jobs.SCAN_TIMEOUT),
    "scan rate": ({"kind": "scan", "profile": "daily", "targets": ["203.0.113.8/32"]}, "max_rate", jobs.MAX_RATE),
    "discovery timeout": ({"kind": "discover", "names": ["vpn.example.com"]}, "timeout_seconds", jobs.DISCOVER_TIMEOUT),
    "discovery names": ({"kind": "discover", "names": ["vpn.example.com"]}, "max_names", jobs.MAX_NAMES_OPTION),
    "probe timeout": (
        {"kind": "probe", "targets": [{"name": "www.example.com", "addresses": ["203.0.113.8"]}], **PORTS},
        "timeout_seconds",
        jobs.PROBE_TIMEOUT,
    ),
}


@pytest.mark.parametrize("body, option, bounds", OPTIONS.values(), ids=OPTIONS.keys())
def test_the_builders_and_the_runner_take_the_same_options(easm, tmp_path, body, option, bounds):
    manager = easm.jobs.JobManager(runner_settings(easm, tmp_path))
    for value, takes in ((bounds[0] - 1, False), (bounds[0], True), (bounds[1], True), (bounds[1] + 1, False)):
        with_option = {**body, "options": {option: value}}
        assert admitted(easm, manager, with_option) is takes, value
        if takes:
            assert _build(with_option)["options"] == {option: value}
        else:
            with pytest.raises(ValueError):
                _build(with_option)


def test_what_else_both_refuse(easm, tmp_path):
    manager = easm.jobs.JobManager(runner_settings(easm, tmp_path))
    refused = [
        {"kind": "scan", "profile": "weekly", "targets": ["203.0.113.8/32"], "extra_ports": [22]},
        {"kind": "scan", "profile": "daily", "targets": ["203.0.113.0/24"], "exclude": ["203.0.113.0/24"]},
        {"kind": "scan", "profile": "daily", "targets": ["203.0.0.0/15"]},
        {"kind": "scan", "profile": "daily", "targets": ["2001:db8::/120"]},
        {"kind": "discover"},
        {"kind": "discover", "reverse": ["203.0.96.0/19"]},
        {"kind": "discover", "names": ["vpn.example.com"], "options": {"sources": ["shodanct"]}},
        {"kind": "probe", "targets": [{"name": "www.example.com", "addresses": ["203.0.113.8"]}], "http_ports": [], "tls_ports": []},
        {"kind": "probe", "targets": [{"name": "www.example.com", "addresses": []}]},
    ]
    for body in refused:
        assert not admitted(easm, manager, body), body
        with pytest.raises(ValueError):
            _build(body)


# --- The runner's API, served in this process -----------------------------------------------------


async def _scan(context, request):
    """A scan that writes a host record a target, in one unit, as the real one does per chunk."""
    context.set_progress(step="discovery", chunk=1, chunks=1, family=4)
    for target in request.targets:
        context.write({"type": "host", "address": target, "state": "up", "ports": [{"port": 443, "protocol": "tcp", "state": "open"}]})
    context.details["counts"] = {"hosts_up": len(request.targets)}
    context.unit_done()


async def _discover(context, request):
    for name in request.domains + request.names:
        context.write({"type": "name", "name": name, "addresses": ["203.0.113.8"]})
    context.unit_done()


async def _probe(context, request):
    for target in request.targets:
        context.write({"type": "web", "name": target.name, "address": target.addresses[0], "port": 443, "title": "Café ☕"})
    context.unit_done()


WRITERS = {"scan": _scan, "discover": _discover, "probe": _probe}


@asynccontextmanager
async def served(easm, settings, *, runners=None, warnings=(), token=TOKEN):
    """The runner's app, its jobs started, and CoPilot's client talking to it in this process."""
    app = easm.main.create_app(settings, toolchain=runner_toolchain(easm, settings, warnings), runners={**WRITERS, **(runners or {})})
    manager = app.state.jobs
    await manager.startup()
    try:
        async with RunnerClient("http://copilot-easm.test", token, transport=httpx.ASGITransport(app=app)) as client:
            yield client
    finally:
        await manager.shutdown()


async def finished(client: RunnerClient, job_id: str):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 10
    while True:
        job = await client.job(job_id)
        if job.finished:
            return job
        assert loop.time() < deadline, "the job didn't end"
        await asyncio.sleep(0.01)


async def records_of(client: RunnerClient, job_id: str):
    async with client.result(job_id) as result:
        records = [record async for record in result.records()]
        return result, records


def refusal(coroutine) -> RunnerError:
    with pytest.raises(RunnerError) as error:
        asyncio.run(coroutine)
    return error.value


def test_health_is_read_field_by_field(easm, tmp_path):
    async def scenario():
        async with served(easm, runner_settings(easm, tmp_path), warnings=("nmap_untested_version",)) as client:
            return await client.health()

    health = asyncio.run(scenario())
    assert health.schema_supported and health.runner_version == easm.package.__version__
    assert (health.nmap_version, health.raw_mode, health.warnings) == ("7.993", "capability", ["nmap_untested_version"])
    assert health.tools == {tool: "1.0.0" for tool in runner_client.TOOLS}
    assert health.profiles == list(jobs.PROFILES)
    assert (health.packet_budget, health.max_concurrent, health.process_rate) == (300, 2, easm.profiles.process_rate(300, 2))
    assert (health.running, health.jobs) == (0, 0)
    assert health.user_agent == easm.settings.DEFAULT_USER_AGENT
    assert health.public_addresses == ["203.0.113.250"]
    assert (health.default_sources, health.opt_in_sources) == (list(jobs.DEFAULT_SOURCES), list(jobs.OPT_IN_SOURCES))


def test_a_scan_runs_from_start_to_result_and_is_deleted(easm, tmp_path):
    body = jobs.scan_job("daily", ["203.0.113.8/32", "198.51.100.0/30", "2001:db8::8/128"], ["198.51.100.1/32"], [8834])

    async def scenario():
        async with served(easm, runner_settings(easm, tmp_path)) as client:
            started = await client.start_job(body)
            job = await finished(client, started.job_id)
            result, records = await records_of(client, started.job_id)
            await client.delete_job(started.job_id)
            with pytest.raises(RunnerError) as gone:
                await client.job(started.job_id)
            await client.delete_job(started.job_id)
            return started, job, result, records, gone.value

    started, job, result, records, gone = asyncio.run(scenario())
    assert (started.kind, started.profile, started.status, started.timeout_seconds) == ("scan", "daily", "running", 600)
    assert started.created_at is not None and started.created_at.tzinfo is None
    assert (job.status, job.records, job.error_code, job.has_result) == ("completed", 3, None, True)
    assert job.started_at is not None and job.finished_at is not None and job.progress == {}
    assert result.summary["job_id"] == started.job_id and result.summary["counts"] == {"hosts_up": 3}
    assert (result.status, result.expected, result.read, result.skipped) == ("completed", 3, 3, 0)
    assert [record["address"] for record in records] == body["targets"]
    assert gone.reason == "not_found" and gone.code == "not_found"


def test_discovery_and_probe_results_are_read_too(easm, tmp_path):
    discovery = jobs.discover_job(domains=["example.com"], names=["vpn.example.com"])
    probe = jobs.probe_job([("www.example.com", ["203.0.113.8"]), ("example.com", ["2001:db8::8"])], http_ports=[443], tls_ports=[443])

    async def scenario():
        async with served(easm, runner_settings(easm, tmp_path)) as client:
            found = []
            for body in (discovery, probe):
                job = await client.start_job(body)
                await finished(client, job.job_id)
                found.append(await records_of(client, job.job_id))
            return found

    (discovered, names_found), (probed, pages) = asyncio.run(scenario())
    assert discovered.summary["kind"] == "discover" and discovered.summary["profile"] is None
    assert [record["name"] for record in names_found] == ["example.com", "vpn.example.com"]
    assert probed.summary["kind"] == "probe" and [page["title"] for page in pages] == ["Café ☕", "Café ☕"]


def test_a_running_job_reports_its_progress_and_warnings_and_has_no_result_yet(easm, tmp_path):
    async def scenario():
        release = asyncio.Event()

        async def scanning(context, request):
            context.warn("too_many_open_ports")
            context.set_progress(step="syn", chunk=2, chunks=3, family=6)
            context.job.progress["percent"] = 41.27
            await release.wait()

        async with served(easm, runner_settings(easm, tmp_path), runners={"scan": scanning}) as client:
            started = await client.start_job(jobs.scan_job("weekly", ["2001:db8::8/128"]))
            while (await client.job(started.job_id)).progress.get("step") != "syn":
                await asyncio.sleep(0.01)
            running = await client.job(started.job_id)
            health = await client.health()
            with pytest.raises(RunnerError) as early:
                await records_of(client, started.job_id)
            await client.delete_job(started.job_id)
            with pytest.raises(RunnerError) as gone:
                await client.job(started.job_id)
            return running, health, early.value, gone.value

    running, health, early, gone = asyncio.run(scenario())
    assert (running.status, running.finished, running.has_result) == ("running", False, False)
    assert running.progress == {"step": "syn", "chunk": 2, "chunks": 3, "family": 6, "percent": 41.3}
    assert running.warnings == {"too_many_open_ports": 1}
    assert (health.running, health.jobs) == (1, 1)
    assert (early.reason, early.status, early.code) == ("not_ready", 409, "not_ready")
    assert gone.reason == "not_found"


def test_a_partial_job_keeps_what_finished_and_says_why(easm, tmp_path):
    async def scanning(context, request):
        context.write({"type": "host", "address": "203.0.113.8"})
        context.write({"type": "host", "address": "203.0.113.9"})
        context.unit_done()
        context.write({"type": "host", "address": "203.0.113.10"})
        raise easm.jobs.JobFailure("nmap_failed")

    async def scenario():
        async with served(easm, runner_settings(easm, tmp_path), runners={"scan": scanning}) as client:
            started = await client.start_job(jobs.scan_job("daily", ["203.0.113.8/31", "203.0.113.10/32"]))
            job = await finished(client, started.job_id)
            return job, await records_of(client, started.job_id)

    job, (result, records) = asyncio.run(scenario())
    assert (job.status, job.error_code, job.records, job.has_result) == ("partial", "nmap_failed", 2, True)
    assert job.error_code in runner_client.JOB_ERRORS
    assert result.status == "partial" and result.summary["error"]["code"] == "nmap_failed"
    assert [record["address"] for record in records] == ["203.0.113.8", "203.0.113.9"]


def test_a_failed_job_has_no_result(easm, tmp_path):
    async def failing(context, request):
        raise easm.jobs.JobFailure("no_raw_socket")

    async def scenario():
        async with served(easm, runner_settings(easm, tmp_path), runners={"scan": failing}) as client:
            started = await client.start_job(jobs.scan_job("udp", ["203.0.113.8/32"]))
            job = await finished(client, started.job_id)
            with pytest.raises(RunnerError) as no_result:
                await records_of(client, started.job_id)
            return job, no_result.value

    job, no_result = asyncio.run(scenario())
    assert (job.status, job.error_code, job.has_result) == ("failed", "no_raw_socket", False)
    assert job.error_code in runner_client.JOB_ERRORS
    assert no_result.reason == "not_ready"


def test_a_refusal_names_fields_and_problems_never_values(easm, tmp_path):
    async def scenario(body):
        async with served(easm, runner_settings(easm, tmp_path)) as client:
            await client.start_job(body)

    # The builders leave public space to the caller and the runner: the runner refuses private space.
    not_public = refusal(scenario(jobs.scan_job("daily", ["203.0.113.8/32", "10.20.30.40/32"])))
    assert (not_public.reason, not_public.status, not_public.code) == ("refused", 422, "refused_target")
    assert not_public.fields == [{"field": "targets.1", "problem": "not_public"}]
    assert "10.20.30.40" not in f"{not_public} {not_public.message} {not_public.fields}"
    too_wide = refusal(scenario({"kind": "scan", "profile": "daily", "targets": ["198.51.100.8/8"]}))
    assert (too_wide.reason, too_wide.code, too_wide.fields) == (
        "refused",
        "invalid_request",
        [{"field": "targets.0", "problem": "too_wide"}],
    )
    unknown = refusal(scenario({**jobs.discover_job(names=["vpn.example.com"]), "actor": "someone"}))
    assert (unknown.reason, unknown.code, unknown.fields) == (
        "refused",
        "invalid_request",
        [{"field": "actor", "problem": "extra_forbidden"}],
    )


def test_the_runners_refusals_become_copilots_reasons(easm, tmp_path):
    async def health(settings, token=TOKEN):
        async with served(easm, settings, token=token) as client:
            await client.health()

    wrong_token = refusal(health(runner_settings(easm, tmp_path), token="w" * 40))
    assert (wrong_token.reason, wrong_token.status, wrong_token.code) == ("token_rejected", 401, "unauthorized")
    no_token = refusal(health(runner_settings(easm, tmp_path, token=None)))
    assert (no_token.reason, no_token.status, no_token.code) == ("runner_not_configured", 503, "not_configured")

    async def crowded(changes, wait):
        release = asyncio.Event()

        async def scanning(context, request):
            if wait:
                await release.wait()
            context.unit_done()

        async with served(easm, runner_settings(easm, tmp_path, **changes), runners={"scan": scanning}) as client:
            first = await client.start_job(jobs.scan_job("daily", ["203.0.113.8/32"]))
            if not wait:
                await finished(client, first.job_id)
            await client.start_job(jobs.scan_job("daily", ["203.0.113.9/32"]))

    busy = refusal(crowded({"max_concurrent": 1}, wait=True))
    assert (busy.reason, busy.status, busy.code) == ("busy", 429, "busy")
    full = refusal(crowded({"max_jobs": 1}, wait=False))
    assert (full.reason, full.status, full.code) == ("full", 429, "too_many_jobs")

    async def unknown():
        async with served(easm, runner_settings(easm, tmp_path)) as client:
            await client.job("0" * 32)

    missing = refusal(unknown())
    assert (missing.reason, missing.status, missing.code) == ("not_found", 404, "not_found")


# --- The runner of the other tests ----------------------------------------------------------------
#
# ``fake.FakeRunner`` writes what a runner would. Here the runner does it itself: its real jobs, with the
# stand-ins for Nmap and ProjectDiscovery's tools its own tests use, which are told what the ``fake.Net`` is.

RUNNER_FAKES = RUNNER_DIR / "tests" / "fakes"
STARTED = datetime(2026, 12, 21, 3)


def _element(value, key=None) -> ElementTree.Element:
    """A script's data as Nmap writes it: tables of elements, named or not."""
    found = ElementTree.Element("elem" if isinstance(value, (str, int)) else "table", {"key": key} if key else {})
    if found.tag == "elem":
        found.text = str(value)
    else:
        found.extend(_elements(value))
    return found


def _elements(value) -> list:
    return [_element(entry, key) for key, entry in value.items()] if isinstance(value, dict) else [_element(entry) for entry in value]


def _certificate_elements(data: dict) -> list:
    sans = ", ".join([f"DNS:{name}" for name in data["san"]["dns"]] + [f"IP Address:{address}" for address in data["san"]["ip"]])
    extension = {"name": "X509v3 Subject Alternative Name", "value": sans}
    said = {key: data[key] for key in ("subject", "issuer", "pubkey", "sig_algo", "sha256")}
    dates = {"notBefore": data["not_before"], "notAfter": data["not_after"]}
    return _elements({**said, "validity": dates, "extensions": [extension]})


def _host_key_elements(data: dict) -> list:
    keys = {fake.host_key(key)[1]: fake.host_key(key)[0] for key in ("one", "two")}
    return [
        _element({"type": key["type"], "bits": key["bits"], "key": base64.b64encode(keys[key["sha256"]]).decode()}) for key in data["keys"]
    ]


def _scripts(found: dict) -> dict:
    as_xml = {"ssl-cert": _certificate_elements, "ssh-hostkey": _host_key_elements}
    world = {}
    for script, said in found.items():
        entry = world[script] = {"log": "finished"}
        if said.get("outcome") == "timeout":
            entry["log"] = "timeout"
        elif said.get("outcome") == "failed":
            # Nmap's own bug ends a script like any other: what makes it a failure is what it didn't say.
            entry["log"] = {"error": "threw", "nmap_bug": "finished"}.get(said["reason"], f"reason:{said['reason']}")
        if said.get("output"):
            entry["output"] = said["output"]
        if said.get("data"):
            entry["elems"] = "".join(ElementTree.tostring(found, "unicode") for found in as_xml.get(script, _elements)(said["data"]))
    return world


def _nmap_world(net: fake.Net, after: int) -> dict:
    def ports(found):
        return {number: {**entry, "scripts": _scripts(entry["scripts"])} for number, entry in found.items()}

    hosts = {
        address: {**vars(host), "tcp": ports(host.tcp), "udp": ports(host.udp), "host_scripts": _scripts(host.host_scripts)}
        for address, host in net.hosts.items()
    }
    failing = net.failing - {"subfinder", "tlsx"}
    fail = {"pass": min(failing), "mode": "exit", "after": after} if failing else None
    return {"hosts": hosts, "send_errors": sorted(net.send_errors), "fail": fail}


def _pd_world(net: fake.Net, body: dict) -> dict:
    listed = {}
    for name, sources in sorted(net.listed.items()):
        labels = name.split(".")
        for at in range(len(labels) - 1):
            listed.setdefault(".".join(labels[at:]), []).append([name, sources])
    asked = {*net.names, *net.listed, *body.get("domains", []), *body.get("names", [])}

    def certificate(cert):
        said = cert.probe()
        return {
            **{key: said[key] for key in ("subject_dn", "subject_cn", "issuer_dn", "issuer_cn", "not_before", "not_after", "self_signed")},
            **{"subject_an": said["san"], "fingerprint_hash": {"sha256": said["sha256"]}},
        }

    def page(name, port, entry):
        if "address" not in entry:
            return {"error": {"timeout": "context deadline exceeded (timeout)", "failed": "something else"}[entry["status"]]}
        renamed = {"address": "host_ip", "server": "webserver", "technologies": "tech"}
        said = {renamed.get(key, key): value for key, value in entry.items() if key != "certificate"}
        shown = entry.get("certificate")
        return {"url": f"{entry['scheme']}://{name}:{port}", **said, **({"tls": certificate(shown)} if shown else {})}

    def handshake(entry):
        if "certificate" not in entry:
            return {"probe_status": False, "error": entry["status"]}
        return {"tls_version": entry["version"], "cipher": entry["cipher"], **certificate(entry["certificate"])}

    return {
        "subfinder": listed,
        "dns": {name: net.resolve(name) for name in asked},
        "wildcard": net.wildcards,
        "ptr": net.ptr,
        "edges": net.edges,
        "http": {f"{name}:{port}": page(name, port, entry) for (name, port), entry in net.sites.items()},
        "tls": {f"{address}:{port}:{name}": handshake(entry) for (address, port, name), entry in net.tls.items()},
        "fail": next(({"tool": tool, "exit": 1} for tool in ("subfinder", "tlsx") if tool in net.failing), None),
    }


def _comparable(job, summary: dict, records: list) -> tuple:
    """A job, its summary and its records, without what differs from one job to the next."""
    said = {key: value for key, value in summary.items() if key not in ("job_id", "started_at", "finished_at")}
    said["source"] = {key: value if key == "declared" else "an address" for key, value in summary.get("source", {}).items()}
    said["error"] = (summary["error"] or {}).get("code")  # its text isn't read
    if "groups" in said:
        said["groups"] = [
            {**group, "started_at": bool(group["started_at"]), "finished_at": bool(group["finished_at"])} for group in said["groups"]
        ]
    if "passes" in said:
        said["passes"] = [{key: value for key, value in entry.items() if key != "arguments"} for entry in said["passes"]]
    for record in records:
        for entry in record.get("ports", []):
            entry["scripts"].sort(key=lambda script: script["id"])
        record.get("host_scripts", []).sort(key=lambda script: script["id"])
    same = replace(job, job_id="", created_at=None, started_at=None, finished_at=None, timeout_seconds=0)
    return same, said, records


async def _done(client: RunnerClient, body: dict, wait) -> tuple:
    job = await client.start_job(body)
    await wait(client, job.job_id)
    result, records = await records_of(client, job.job_id)
    return _comparable(await client.job(job.job_id), result.summary, records)


def _by_the_runner(easm, tmp_path, net, body, after) -> tuple:
    worlds = {"FAKE_NMAP_WORLD": _nmap_world(net, after), "FAKE_PD_WORLD": _pd_world(net, body)}
    environment = {}
    for name, world in worlds.items():
        environment[name] = str(tmp_path / f"{name}.json")
        Path(environment[name]).write_text(json.dumps(world))
    nmap = (sys.executable, str(RUNNER_FAKES / "fake_nmap.py"))
    settings = runner_settings(
        easm,
        tmp_path,
        nmap_cmd=nmap,
        nmap_raw_cmd=(*nmap, "--fake-raw"),
        tool_cmds={tool: (sys.executable, str(RUNNER_FAKES / "fake_pd.py"), tool) for tool in easm.settings.PD_TOOLS},
        extra_env={**environment, "FAKE_RECORD_DIR": str(tmp_path / "calls")},
    )

    async def scenario():
        async with served(easm, settings, runners=easm.main.RUNNERS) as client:
            return await _done(client, body, finished), await client.health()

    return asyncio.run(scenario())


def _by_the_fake(net, body, ending) -> tuple:
    now = [STARTED]
    runner = fake.FakeRunner(net, lambda: now[0])
    runner.endings[body["kind"]].append(ending)

    async def an_hour(client, job_id):
        now[0] += timedelta(hours=1)

    async def scenario():
        async with RunnerClient("http://copilot-easm.test", fake.TOKEN, transport=httpx.MockTransport(runner)) as client:
            return await _done(client, body, an_hour), await client.health()

    return asyncio.run(scenario())


def _internet() -> fake.Net:
    """A bit of everything a job can come across."""
    net, cert = fake.Net(), fake.Cert(("www.example.com", "example.com"), addresses=("192.0.2.10",))
    # Names: with one address and with several, an alias, one that only resolves inside, one that's gone.
    net.name("example.com", "192.0.2.10")
    net.name("www.example.com", "192.0.2.10", "2001:db8::10", listed=["crtsh", "anubis"])
    net.name("shop.example.com", "198.51.100.7", cname=["shops.example.net"], listed=["rapiddns"])
    net.name("alias.example.com", cname=["gone.example.net"])
    net.name("inside.example.com", "10.0.0.7", listed=["commoncrawl"])
    net.listed["old.example.com"] = ["scanmalware"]
    # A wildcard: two names nobody made, one that has a record of its own, and one that is an alias like it.
    net.wildcards["dev.example.com"] = fake.answer("198.51.100.9", cname=["apps.example.net"])
    net.listed.update({"a.dev.example.com": ["crtsh"], "b.dev.example.com": ["crtsh", "commoncrawl"]})
    net.name("real.dev.example.com", "198.51.100.10", listed=["crtsh"])
    net.name("same.dev.example.com", "198.51.100.11", cname=["apps.example.net"], listed=["crtsh"])
    net.edges = {"198.51.100.7": {"cdn": "cloudflare"}, "198.51.100.9": {"cloud": "aws"}, "192.0.2.10": {"waf": "incapsula"}}
    net.ptr = {"192.0.2.10": ["www.example.com", "a.example.org"], "2001:db8::10": ["six.example.com"]}
    # Hosts: web and SSH behind a firewall, one without, one that slows down, and what can go wrong.
    said = {"output": "it says so", "data": {"Product_Version": "10.0.20348"}}
    unread, lost = {"outcome": "failed", "reason": "error"}, {"outcome": "failed", "reason": "nmap_bug"}
    site = fake.https(cert, cpe=["cpe:/a:igor_sysoev:nginx:1.24.0"], scripts={"http-ntlm-info": said})
    net.host("192.0.2.10", {22: fake.ssh(), 443: site, 8834: fake.guessed("nessus")})
    net.host(
        "192.0.2.11",
        {
            21: fake.port("ftp", product="vsftpd", version="3.0.5", scripts={"ftp-anon": {}, "banner": {"outcome": "timeout"}}),
            445: fake.port("microsoft-ds", connect_state="filtered"),
            3389: fake.port("ms-wbt-server", scripts={"rdp-ntlm-info": lost, "rdp-enum-encryption": unread, "ssl-cert": {}}),
            9200: fake.port(),
        },
        rest="closed",
        host_scripts={"smb-protocols": {"output": "SMB 2.0.2", "data": {"dialects": ["2:0:2", "3:1:1"]}}, "smb-os-discovery": {}},
    )
    net.host("192.0.2.12", {443: fake.https(cert), 5432: fake.port("postgresql")}, timeout=("top_ports", "udp"))
    net.host("192.0.2.13", {443: fake.https(cert)}, timeout=("must_not_miss", "services"))
    net.host("192.0.2.14", {443: fake.https(cert, version="1.26.0")}, timeout=("tls",))
    net.host("192.0.2.15", {22: fake.ssh()}, timeout=("top_ports", "must_not_miss", "all_ports"))
    net.host("192.0.2.16", missing=True)
    net.host("192.0.2.17", {number: fake.port("http") for number in range(10000, 10400)})
    net.host("198.51.100.20", {22: fake.ssh("8.9p1", "two"), 443: fake.https(cert)})
    net.host("2001:db8::10", {443: fake.https(cert)}, rest="closed")
    net.host("2001:db8::11", {443: fake.https(cert)}, no_route=True)
    recursion = {"dns-recursion": {"output": "Recursion appears to be enabled"}, "ntp-info": {"outcome": "failed", "reason": "stopped"}}
    net.hosts["192.0.2.10"].udp = {53: fake.port("domain", product="dnsmasq", version="2.90", scripts=recursion), 123: fake.guessed("ntp")}
    # Websites: with TLS, without, too slow, moved since its name was looked up, on a platform that moves all the time.
    net.site("www.example.com", "192.0.2.10", cert, technologies=["Nginx:1.24.0"], content_type="text/html", content_length=612)
    net.site("example.com", "192.0.2.10", title="It works")
    net.site("shop.example.com", "203.0.113.99", cert)
    net.site("files.example.com", "203.0.113.98", cert, anywhere=True, status_code=403)
    net.sites[("slow.example.com", 443)] = {"status": "timeout"}
    net.tls[("198.51.100.20", 443, "slow.example.com")] = {"status": "timeout"}
    return net


HOSTS = [f"192.0.2.{last}/32" for last in (10, 11, 12, 13, 14, 15, 16, 17, 40)] + [
    "198.51.100.20/32",
    "2001:db8::10/128",
    "2001:db8::11/128",
]
MANY = ["192.0.2.0/24", "198.51.100.0/28", "198.51.100.20/32", "2001:db8::10/128"]
LEADING_TO = [("www.example.com", ["192.0.2.10", "2001:db8::10"]), ("example.com", ["192.0.2.10"]), ("shop.example.com", ["192.0.2.10"])]
LEADING_TO += [("slow.example.com", ["198.51.100.20"]), ("files.example.com", ["198.51.100.31", "198.51.100.30"])]
#: A job, what breaks while it runs, and how it ends then.
SCANS = {
    "discovery": (
        jobs.discover_job(
            ["example.com"],
            ["alias.example.com", "www.example.com", "no.example.com"],
            ["192.0.2.8/29", "2001:db8::10/128"],
        ),
    ),
    "discovery with other sources": (jobs.discover_job(["example.com", "dev.example.com"], sources=["rapiddns", "anubis"]),),
    "discovery without subfinder": (jobs.discover_job(["example.com"], ["alias.example.com"]), "subfinder"),
    "daily": (jobs.scan_job("daily", HOSTS, ["192.0.2.40/32"], [8834, 10007], ssl_enum_ciphers=True),),
    "daily, slowly": (jobs.scan_job("daily", HOSTS, max_rate=50),),
    "daily without services": (jobs.scan_job("daily", HOSTS), "services"),
    "daily without TLS": (jobs.scan_job("daily", HOSTS), "tls"),
    "weekly": (jobs.scan_job("weekly", HOSTS),),
    "udp": (jobs.scan_job("udp", HOSTS),),
    "in groups": (jobs.scan_job("daily", MANY, ["198.51.100.0/30"]),),
    "in groups, stopped": (jobs.scan_job("daily", MANY), "top_ports", fake.Ending("partial", "nmap_failed", 1)),
    "probe": (jobs.probe_job(LEADING_TO),),
    "probe of TLS": (jobs.probe_job(LEADING_TO, http_ports=[], tls_ports=[443, 8443]),),
    "probe of names that stay": (jobs.probe_job(LEADING_TO[:2]),),
    "probe, stopped": (jobs.probe_job(LEADING_TO), "tlsx", fake.Ending("partial", "tool_failed", 2)),
}


@pytest.mark.parametrize("scan", SCANS.values(), ids=SCANS.keys())
def test_the_runner_of_the_other_tests_writes_what_the_runner_writes(easm, tmp_path, monkeypatch, scan):
    body, failing, ending = (*scan, None, None)[:3]
    # The ports that Nmap's stand-in calls the top ones.
    sys.path.insert(0, str(RUNNER_FAKES))
    monkeypatch.setattr(fake.Scan, "top", frozenset(importlib.import_module("fake_nmap").FAKE_TOP))
    sys.path.remove(str(RUNNER_FAKES))
    net = _internet()
    net.send_errors = {"must_not_miss"} if ending else set()
    net.failing = {failing} if failing else set()
    (job, summary, records), health = _by_the_runner(easm, tmp_path, net, body, after=1 if ending else 0)
    (fake_job, fake_summary, fake_records), fake_health = _by_the_fake(net, body, ending)
    assert fake_records == records
    assert fake_summary == summary
    assert fake_job == job
    assert fake_health == health
