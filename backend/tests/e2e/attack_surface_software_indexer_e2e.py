"""E2E for #1468 against a real indexer — NOT collected by pytest; run by hand.

What answers on an agent's port, and which vulnerabilities Wazuh lists in it, is read from Wazuh's inventory and its
vulnerability index (``services/software_facts.py``). ``tests/inventory_support`` answers those searches for the other
tests; this runs them on a real OpenSearch, three shards, with the fields typed as Wazuh 4.14 types them (``strict``,
and no text of more than 1,024 characters indexed), and checks that:

  A) for every read the unit tests make, it says what the stand-in says;
  B) every pattern in the lists finds the same names in the indexer as in Python, and the descriptions that Python takes;
  C) an indexer without any of these indices knows nothing, and that is no error;
  D) a full batch of agents is read in good time, and little of what they have.

Start a disposable OpenSearch as ``customer_portal_exposure_indexer_e2e.py`` says, then:

    .venv/bin/python tests/e2e/attack_surface_software_indexer_e2e.py [agents for D, default 250]

No MySQL. Without an OpenSearch at E2E_OPENSEARCH_URL it says so and exits 0.
"""

import asyncio
import os
import sys
import time

os.environ.setdefault("JWT_SECRET", "e2e-test-secret-not-the-default")

import pytest  # noqa: E402
from elasticsearch7 import AsyncElasticsearch  # noqa: E402
from elasticsearch7.helpers import async_bulk  # noqa: E402

from app.agents.asset_context.services import inventory  # noqa: E402
from app.agents.asset_context.utils.software import matches  # noqa: E402
from app.attack_surface.services import port_software  # noqa: E402
from app.attack_surface.services import software_facts  # noqa: E402
from app.attack_surface.utils.port_software import PARTS  # noqa: E402
from app.attack_surface.utils.port_software import PRODUCTS  # noqa: E402
from app.attack_surface.utils.port_software import description_pattern  # noqa: E402
from app.attack_surface.utils.port_software import is_about  # noqa: E402
from tests.e2e.automatic_tags_indexer_e2e import NAMES  # noqa: E402
from tests.e2e.automatic_tags_indexer_e2e import forget  # noqa: E402
from tests.e2e.automatic_tags_indexer_e2e import index_of  # noqa: E402
from tests.e2e.automatic_tags_indexer_e2e import real_client  # noqa: E402
from tests.e2e.automatic_tags_indexer_e2e import store  # noqa: E402
from tests.e2e.customer_portal_exposure_indexer_e2e import URL  # noqa: E402
from tests.e2e.customer_portal_exposure_indexer_e2e import reachable  # noqa: E402
from tests.inventory_support import KINDS  # noqa: E402
from tests.inventory_support import RPC  # noqa: E402
from tests.inventory_support import VULNERABILITIES  # noqa: E402
from tests.inventory_support import flaw  # noqa: E402
from tests.inventory_support import host  # noqa: E402
from tests.test_attack_surface_software_facts import at  # noqa: E402
from tests.test_attack_surface_software_facts import behind  # noqa: E402
from tests.test_attack_surface_software_facts import flaws  # noqa: E402
from tests.test_attack_surface_software_rules import DESCRIPTIONS  # noqa: E402
from tests.test_attack_surface_software_rules import PROCESSES  # noqa: E402

FILES = ("tests/test_attack_surface_software_facts.py", "tests/test_attack_surface_port_software.py")
read_software = software_facts.read_software
#: Names the lists are about, in either case, beside those of the automatic tags.
CALLED = sorted(
    {name for name in NAMES if name}
    | {
        word
        for process, package, _ in PROCESSES
        for name in (process, package)
        for word in (name, name.upper(), f"{name}.exe", f"x{name}", f"{name}x")
    }
    | {service for part in PARTS for service in part.services.split("|") if service}
    | {
        "javaw.exe",
        "beam.smp",
        "erl.exe",
        "openresty",
        "OpenResty",
        "wazuh-indexer",
        "wazuh-manager",
        "wazuh-remoted",
        "Xvnc",
        "x0vncserver",
        "tigervnc-standalone-server",
        "zabbix_agent2",
        "zabbix-agent2",
        "zabbix-server-mysql",
        "zabbix_server",
        "zabbix-proxy-sqlite3",
        "zabbix_proxy",
        "strongswan-starter",
        "charon-systemd",
        "cockpit-tls",
        "OpenVPN 2.6.12-I001 amd64",
        "openvpnserv.exe",
        "imap-login",
        "dovecot-imapd",
        "in.telnetd",
        "telnetd",
        "in.tftpd",
        "tftpd-hpa",
        "docker-ce",
        "grafana-server",
        "grafana-enterprise",
        "EdgeTransport.exe",
        "MSExchangeIS",
        "MSExchangeFrontendTransport",
        "OWSTIMER.EXE",
        "SPTimerV4",
        "Microsoft SharePoint Server 2019",
        "Apache Tomcat 10.1 Tomcat10 (remove only)",
        "Redis on Windows (x64)",
        "miniserv.pl",
        "rpc.mountd",
        "percona-server-server-8.0",
        "MongoDB 8.0.4 (64 bit)",
        "mongodb-enterprise-server",
        "bind9.18",
        "isc-bind-bind",
        "nfs-kernel-server",
    }
    | set(
        "chrony chronyd cockpit-ws cups cups-daemon cupsd cups-browsed dnsmasq dnsmasq-base elasticsearch etcd etcd-server freeradius radiusd haproxy "
        "krb5-kdc krb5-admin-server krb5kdc kadmind krb5-user libreswan ntpd ntp ntpsec ntpdate opensearch opensearch-dashboards pdns pdns-server "
        "pdns-recursor pdns_server pdns_recursor pluto proftpd proftpd-core proftpd-basic proftpd-mod-crypto rabbitmq-server sendmail sendmail-bin "
        "sendmail-mta sendmail-cf slapd openldap-servers openldap-clients squid squid-openssl squidGuard vsftpd webmin".split(),
    ),
)
results = []


def check(name, passed, detail=""):
    results.append((name, passed, detail))
    print(f"  {'PASS' if passed else 'FAIL'}  {name}" + (f"  [{str(detail)[:600]}]" if detail and not passed else ""))


class Twice:
    """A pytest plugin: what a test reads is read again on the real indexer, from the same documents."""

    def __init__(self):
        self.reads = 0
        self.different = []
        self.failed = []

    @pytest.fixture(autouse=True)
    def _twice(self, monkeypatch, request):
        async def both(client, asked):
            found = await read_software(client, asked)
            documents = {kind: [{**doc} for doc in client.clients[kind].indexer.docs] for kind in KINDS}
            for document in (document for kind in KINDS for document in documents[kind]):
                document.pop("_id")
            real = await real_client("")
            try:
                await store(real, lambda: [documents])
                again = await read_software(real, asked)
            finally:
                await real.close()
            self.reads += 1
            if again != found:
                self.different.append(f"{request.node.name}: {again} vs {found}")
            return found

        for module in (software_facts, port_software):
            monkeypatch.setattr(module, "read_software", both)

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.failed.append(report.nodeid)


async def same_names(admin):
    print("\n=== B) the same names ===")
    await store(admin, lambda: [])
    services, vulnerabilities = index_of("services"), index_of(VULNERABILITIES)
    await async_bulk(admin, ({"_index": services, "_source": {"service": {"id": name}}} for name in CALLED), refresh=True)
    texts = [description for description, _ in DESCRIPTIONS]
    texts += [text.upper() for text in texts] + [f"{text} {'word ' * 100}" for text in texts]
    documents = ({"_index": vulnerabilities, "_source": {"vulnerability": {"description": text}}} for text in texts)
    await async_bulk(admin, documents, refresh=True)

    async def found(index, field, pattern):
        first, last = field.split(".")
        answer = await admin.search(index=index, body={"size": 1000, "query": inventory._name(field, pattern)})
        return sorted({hit["_source"][first][last] for hit in answer["hits"]["hits"]})

    patterns = {getattr(product, part) for product in PRODUCTS for part in ("processes", "packages", "runs_in", "behind_iis")}
    patterns |= {part.services for part in PARTS}
    unused = []
    different = []
    for pattern in sorted(patterns - {""}):
        real, python = await found(services, "service.id", pattern), sorted({name for name in CALLED if matches(pattern, name)})
        if real != python:
            different.append(f"{pattern}: {real} vs {python}")
        if not python:
            unused.append(pattern)
    check(f"{len(patterns) - 1} patterns for names", not different, "; ".join(different))
    check("...each with a name to find", not unused, unused)
    missed = {}
    for part in PARTS:
        wanted = {text for text in texts if is_about(part, text)}
        missing = wanted - set(await found(vulnerabilities, "vulnerability.description", description_pattern(part)))
        if missing:
            missed[part.name] = sorted(missing)[:3]
    check(f"{len(PARTS)} patterns for descriptions find what Python takes", not missed, missed)


def server(number, count):
    """A web server or a terminal server with all that a real one has, which is mostly beside the point."""
    windows, called = number % 2 == 0, f"srv-{number:05d}"
    packages = [(f"package-{n}", f"1.{n}", rf"C:\Program Files\Package {n}" if windows else "") for n in range(count)]
    listed = [
        flaw(f"CVE-2025-{n:05d}", f"package-{n % count}", "1.0", description=f"A flaw. {'Words about it. ' * 20}") for n in range(count)
    ]
    processes = [(10_000 + n, f"program-{n}", 1 if not windows else 760) for n in range(count // 2)]
    if windows:
        listed += [flaw(f"CVE-2026-{n:05d}", description=f"Windows Kernel Vulnerability {n}. {'Words. ' * 40}") for n in range(count)]
        listed.append(flaw("CVE-2026-99999", description="Windows Remote Desktop Services Remote Code Execution Vulnerability"))
        running = [("TermService", 1200, f"{RPC} -s TermService"), ("LanmanServer", 1300, RPC), *(f"Service{n}" for n in range(60))]
        sockets = [("svchost.exe", "0.0.0.0", 3389, 1200), ("System", "::", 445), *(("svchost.exe", "::", 49_664 + n) for n in range(20))]
        return host(
            f"{number:05d}",
            called,
            running=running,
            listening=sockets,
            packages=packages,
            processes=processes,
            vulnerabilities=listed,
        )
    listed += [flaw("CVE-2026-88888", "nginx", "1.22", fixed_in="1.24")]
    sockets = [("nginx", "0.0.0.0", 443), *(("program-1", "127.0.0.1", 9000 + n) for n in range(20))]
    packages += [("nginx", "1.22", ""), ("openssh-server", "9.2", "")]
    return host(f"{number:05d}", called, "debian", listening=sockets, packages=packages, processes=processes, vulnerabilities=listed)


async def a_full_batch(admin, agents, count=200):
    print(f"\n=== D) {agents} agents ===")
    started = time.perf_counter()
    stored = await store(admin, lambda: (server(number, count) for number in range(agents)))
    print(f"  {stored:,} documents stored in {time.perf_counter() - started:.0f} s")
    asked = {(f"{n:05d}", f"srv-{n:05d}"): [at(3389), at(445)] if n % 2 == 0 else [at(443), at(22)] for n in range(agents)}
    read, documents = [0], inventory.documents

    async def counted(*args):
        async for found in documents(*args):
            read[0] += 1
            yield found

    software_facts.documents = counted
    try:
        started = time.perf_counter()
        found = await read_software(admin, asked)
        took = time.perf_counter() - started
    finally:
        software_facts.documents = documents
    print(f"  read in {took:.1f} s: {read[0]:,} documents, {read[0] / agents:.0f} an agent")
    even, odd = found[("00000", "srv-00000")], found[("00001", "srv-00001")]
    check("Windows", behind(even) == {3389: {"Remote Desktop": "service"}, 445: {"SMB": "system"}}, behind(even))
    check("...and its vulnerabilities", flaws(even) == {"Remote Desktop": ["CVE-2026-99999"], "SMB": []}, flaws(even))
    check("Linux", behind(odd) == {443: {"NGINX": "name"}, 22: {"OpenSSH": "name"}}, behind(odd))
    check("...and its vulnerabilities", flaws(odd) == {"NGINX": ["CVE-2026-88888"], "OpenSSH": []}, flaws(odd))
    check("every agent like these", len({str(sorted(flaws(known).items())) for known in found.values()}) == 2)
    check("in good time", took < 60, f"{took:.0f} s")
    check("little of it", read[0] < stored / 10, f"{read[0]:,} of {stored:,}")


async def the_rest(agents):
    admin = AsyncElasticsearch([URL], timeout=120)
    try:
        await same_names(admin)
        await a_full_batch(admin, agents)
        await forget(admin)
        print("\n=== C) no indices ===")
        (known,) = (await read_software(admin, {("001", "web-01"): [at(443)]})).values()
        check("nothing is known, and that is no error", behind(known) == {443: "no_inventory"} and not known.any_listed, known)
    finally:
        await forget(admin)
        await admin.close()


def main(agents):
    if not asyncio.run(reachable()):
        print(f"SKIPPED: no OpenSearch at {URL} (see the docstring to start one)")
        return True
    print("\n=== A) what the unit tests read ===")
    twice = Twice()
    ended = pytest.main(["-q", "-p", "no:cacheprovider", *FILES], plugins=[twice])
    check("the tests pass", ended == 0, twice.failed)
    check(f"{twice.reads} reads say the same", twice.reads > 50 and not twice.different, "; ".join(twice.different)[:3000])
    asyncio.run(the_rest(agents))

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{'=' * 60}\nRESULT: {passed}/{len(results)} checks passed")
    for name, ok, detail in results:
        if not ok:
            print(f"  FAILED: {name} [{str(detail)[:1500]}]")
    return passed == len(results)


if __name__ == "__main__":
    sys.exit(0 if main(int(sys.argv[1]) if len(sys.argv) > 1 else 250) else 1)
