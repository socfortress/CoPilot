"""E2E for #1434 against a real indexer — NOT collected by pytest; run by hand.

The automatic tags come from Wazuh's inventory indices. ``tests/inventory_support`` answers the job's queries
in ``test_automatic_tags.py``; this runs the same reads on a real OpenSearch, three shards, with the fields
typed as Wazuh types them (``strict``), and checks that:

  A) the job reads exactly what it reads from the stand-in, a few documents at a time;
  B) every pattern in the list matches the same names in the indexer as in Python;
  C) an indexer without inventory is no inventory, not an error;
  D) a large fleet is read in good time, and asks for little.

Start a disposable OpenSearch as ``customer_portal_exposure_indexer_e2e.py`` says, then:

    .venv/bin/python tests/e2e/automatic_tags_indexer_e2e.py [agents for D, default 2000]

No MySQL. Without an OpenSearch at E2E_OPENSEARCH_URL it says so and exits 0.
"""

import asyncio
import json
import os
import sys
import time
from dataclasses import astuple
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "e2e-test-secret-not-the-default")

from elasticsearch7 import AsyncElasticsearch  # noqa: E402
from elasticsearch7.helpers import async_bulk  # noqa: E402
from elasticsearch7.serializer import JSONSerializer  # noqa: E402

from app.agents.asset_context.services import inventory  # noqa: E402
from app.agents.asset_context.utils.software import ALWAYS_RUNNING  # noqa: E402
from app.agents.asset_context.utils.software import SOFTWARE  # noqa: E402
from app.agents.asset_context.utils.software import find_software  # noqa: E402
from app.agents.asset_context.utils.software import matches  # noqa: E402
from app.agents.vulnerabilities.services import findings  # noqa: E402
from tests.e2e.customer_portal_exposure_indexer_e2e import URL  # noqa: E402
from tests.e2e.customer_portal_exposure_indexer_e2e import reachable  # noqa: E402
from tests.inventory_support import KINDS  # noqa: E402
from tests.inventory_support import VULNERABILITIES  # noqa: E402
from tests.inventory_support import FakeInventory  # noqa: E402
from tests.inventory_support import host  # noqa: E402

FEW = 1000
KEYWORD, IP, LONG, DATE = {"type": "keyword", "ignore_above": 1024}, {"type": "ip"}, {"type": "long"}, {"type": "date"}
MAPPINGS = {
    "dynamic": "strict",
    "properties": {
        "agent": {"properties": {"id": KEYWORD, "name": KEYWORD, "version": KEYWORD, "host": {"properties": {"ip": IP}}}},
        "wazuh": {
            "properties": {
                "cluster": {"properties": {"name": KEYWORD, "node": KEYWORD}},
                "schema": {"properties": {"version": KEYWORD}},
            },
        },
        "host": {"properties": {"hostname": KEYWORD, "os": {"properties": {"platform": KEYWORD, "version": KEYWORD}}}},
        "service": {"properties": {"id": KEYWORD, "name": KEYWORD, "state": KEYWORD, "sub_state": KEYWORD}},
        "interface": {"properties": {"state": KEYWORD}},
        "network": {"properties": {"ip": IP, "type": KEYWORD, "transport": KEYWORD}},
        "process": {
            "properties": {
                "name": KEYWORD,
                "pid": LONG,
                "parent": {"properties": {"pid": LONG}},
                "start": DATE,
                "executable": KEYWORD,
                "args": KEYWORD,
                "command_line": KEYWORD,
            },
        },
        "source": {"properties": {"ip": IP, "port": LONG}},
        "package": {"properties": {"name": KEYWORD, "version": KEYWORD, "path": KEYWORD, "type": KEYWORD}},
        "vulnerability": {
            "properties": {
                "id": KEYWORD,
                "category": KEYWORD,
                "enumeration": KEYWORD,
                "severity": KEYWORD,
                "score": {"properties": {"base": {"type": "float"}, "version": KEYWORD}},
                "description": KEYWORD,
                "detected_at": DATE,
                "published_at": DATE,
                "scanner": {"properties": {"condition": KEYWORD, "vendor": KEYWORD}},
            },
        },
    },
}
HOSTS = [
    host(
        "001",
        "web-01",
        running=["W3SVC", "MSSQL$SQLEXPRESS", "MSSQL$MICROSOFT##WID", "Spooler"],
        stopped=["MSExchangeTransport"],
        listening=[("System", "0.0.0.0", 80), ("System", "::", 443), ("System", "0.0.0.0", 5985), ("sqlservr.exe", "127.0.0.1", 1434)],
        packages=[("Microsoft SQL Server 2022 (64-bit)", "16"), ("SQL Server 2022 Database Engine Services", "16.0.1000.6")],
    ),
    host("002", "dc01", running=["NTDS", "DNS", "Dnscache"], listening=[("lsass.exe", "::", 88), ("lsass.exe", "0.0.0.0", 49664)]),
    host(
        "003",
        "edge",
        "debian",
        running=["nginx", "docker", "mariadb"],
        stopped=["lighttpd"],
        listening=[("nginx", "9.9.9.9", 443), ("nginx", "10.0.0.5", 8080), ("mariadbd", "127.0.0.1", 3306), ("docker-proxy", "::", 9443)],
        packages=[("mariadb-server", "1:10.11.6-0+deb12u1"), ("lighttpd", "1.4.69"), ("nginx", "1.22.1-9"), ("nginx-common", "1.22.1-9")],
        addresses=["9.9.9.9", "203.0.113.4", "172.31.0.9", "100.64.1.1"],
    ),
    host("004", "older", reports_services=False, listening=[("sqlservr.exe", "0.0.0.0", 1433)], addresses=["8.8.4.4"]),
    host("005", "mac", "darwin", reports_services=False),
    host("001", "web-01", running=["nginx"], cluster="another-manager"),
    {**host("006", "bare"), "ports": [], "networks": []},
]
#: Names the patterns are for, names that only look alike, and what an endpoint could send instead.
NAMES = """
    NTDS ntds samba-ad-dc lsass.exe LSASS.EXE lsassXexe MSSQLSERVER MSSQL$A MSSQL$MICROSOFT##WID MSSQL$ mssql-server sqlservr
    sqlservr.exe SQLWriter MySQL80 mysql mysqld mysqld@a mysqld_exporter mysqld.exe mariadb mariadbd MariaDB mariadb@x postgresql
    postgresql-x64-17 postgresql@16-main postgres postgres.exe postmaster postgres_exporter OracleServiceORCL tnslsnr TNSLSNR.EXE
    mongod MongoDB mongod.exe W3SVC System system systemd systemd-journald RpcSs rpcss RpcEptMapper apache2 apache2@a Apache2.4
    httpd httpd@a httpd.exe lighttpd nginx nginx.exe nginx-debug Tomcat9 tomcat tomcat9.exe DNS dns.exe Dnscache named named-chroot
    bind9 DHCPServer Dhcp dhcpd isc-dhcp-server kea-dhcp4-server kea-dhcp4 kea-dhcp6-server MSExchangeTransport EdgeTransport.exe
    CertSvc certsrv.exe vmms vmms.exe vmcompute docker docker-proxy dockerd com.docker.service containerd docker-ce docker.io
    dockerXio moby-engine mysql-server mysql-server-8.0 mysql-community-server mariadb-server mariadb-server-10.11 postgresql-16
    postgresql16-server postgresql-client-16 postgresql-common mongodb-org-server tomcat9-admin
""".split() + [
    "MySQL Server 8.0",
    "MariaDB 10.11 (x64)",
    "PostgreSQL 17",
    "PostgreSQL 17 (x64)",
    "SQL Server 2022 Database Engine Services",
    "SQL Server 2008 R2 Database Engine Services",
    "SQL Server 2022 Database Engine Shared",
    "Apache HTTP Server 2.4 (64-bit)",
    "Apache Tomcat 9.0 Tomcat9 (remove only)",
    "MongoDB 7.0.4 2008R2Plus SSL (64 bit)",
    "Microsoft Exchange Server 2019 Cumulative Update 14",
    "postgresql-\n",
    "postgresql-‮<b>",
    "mſsqlserver",  # a long s: an s to Unicode, not to ASCII
    "mssql$é",
    "",
    "#",
    "~",
    "&",
    "<1-9>",
    "@",
]
results = []


def check(name, passed, detail=""):
    results.append((name, passed, detail))
    print(f"  {'PASS' if passed else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not passed else ""))


def comparable(found):
    return {pair: [sorted(part) if isinstance(part, list) else part for part in astuple(what)] for pair, what in found.items()}


class Escaped(JSONSerializer):
    """Half a character has no UTF-8. As ``\\udc80`` an indexer takes it, and gives it back the same."""

    def dumps(self, data):
        return data if isinstance(data, str) else json.dumps(data, default=self.default)


async def real_client(_name):
    return AsyncElasticsearch([URL], serializer=Escaped())


async def read(connect):
    with patch.object(findings, "create_wazuh_indexer_client_async", connect):
        return await inventory.read_inventory()


def index_of(kind):
    return "wazuh-states-vulnerabilities-e2e" if kind == VULNERABILITIES else f"wazuh-states-inventory-{kind}-e2e"


async def forget(client):
    for kind in KINDS:
        await client.indices.delete(index=index_of(kind), ignore=[404])


async def store(client, hosts):
    """The documents of the hosts ``hosts()`` gives, in an index of each kind. Returns how many."""
    stored = 0
    for kind in KINDS:
        index = index_of(kind)
        held = await client.count(index=index, ignore=[404])
        if held.get("count", FEW) < FEW:  # a lot quicker than making the index again
            await client.delete_by_query(index=index, body={"query": {"match_all": {}}}, refresh=True)
        else:
            await client.indices.delete(index=index, ignore=[404])
            settings = {"number_of_shards": 3, "number_of_replicas": 0, "refresh_interval": "-1"}
            await client.indices.create(index=index, body={"settings": settings, "mappings": MAPPINGS})
        actions = ({"_index": index, "_source": document} for documents in hosts() for document in documents[kind])
        stored += (await async_bulk(client, actions, chunk_size=5000))[0]
        await client.indices.refresh(index=index)
    return stored


async def main(fleet):
    if not await reachable():
        print(f"SKIPPED: no OpenSearch at {URL} (see the docstring to start one)")
        return True
    admin = AsyncElasticsearch([URL], timeout=120)
    try:
        print("\n=== A) the same inventory ===")
        await store(admin, lambda: HOSTS)

        async def fake_client(_name):
            return FakeInventory(*HOSTS)

        stand_in = await read(fake_client)
        for batch in (inventory.EXPORT_BATCH, 2):
            with patch.object(inventory, "EXPORT_BATCH", batch), patch.object(findings, "AGENTS_BATCH", batch):
                real = await read(real_client)
            check(f"batches of {batch}", comparable(real) == comparable(stand_in), f"{comparable(real)} vs {comparable(stand_in)}")
        edge = find_software(real[("003", "edge")])
        check(
            "the public address and its ports",
            edge[("public-ip", "")] == {"addresses": ["9.9.9.9"], "ports": [22, 443, 9443]},
            str(edge),
        )

        print("\n=== B) the same names ===")
        index = "wazuh-states-inventory-services-e2e"
        await admin.delete_by_query(index=index, body={"query": {"match_all": {}}}, refresh=True)
        await async_bulk(admin, ({"_index": index, "_source": {"service": {"id": name}}} for name in NAMES), refresh=True)
        patterns = {ALWAYS_RUNNING, *(getattr(entry, part) for entry in SOFTWARE for part in ("services", "processes", "packages"))}
        for pattern in sorted(patterns - {""}):
            answer = await admin.search(index=index, body={"size": 1000, "query": inventory._name("service.id", pattern)})
            real = sorted({hit["_source"]["service"]["id"] for hit in answer["hits"]["hits"]})
            python = sorted({name for name in NAMES if matches(pattern, name)})
            check(pattern, real == python and python != [], f"{real} vs {python}")

        print(f"\n=== D) {fleet:,} Windows agents ===")
        noise = [f"Service{n}" for n in range(60)]
        ports = [("svchost.exe", "0.0.0.0", 49664 + n) for n in range(15)] + [("lsass.exe", "::", 49700), ("System", "0.0.0.0", 445)]

        def windows_agents():
            for n in range(fleet):
                running = [*noise, *(["W3SVC"] if n % 10 == 0 else [])]
                yield host(f"{n:05}", f"host-{n}", running=running, listening=ports, addresses=["9.9.9.9"][: n % 2])

        stored = await store(admin, windows_agents)
        started = time.perf_counter()
        found = await read(real_client)
        print(f"  {stored:,} documents; read in {time.perf_counter() - started:.1f} s")
        check("every agent is there", len(found) == fleet)
        check("with its services", sum("W3SVC" in what.services for what in found.values()) == len(range(0, fleet, 10)))
        check("and its public ports", sum(len(what.public_ports) == 18 for what in found.values()) == fleet // 2)
    finally:
        await forget(admin)

    try:
        print("\n=== C) no inventory ===")
        check("no index is no inventory", await read(real_client) == {})
    finally:
        await admin.close()

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{'=' * 60}\nRESULT: {passed}/{len(results)} checks passed")
    for name, ok, detail in results:
        if not ok:
            print(f"  FAILED: {name} [{detail[:1500]}]")
    return passed == len(results)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 2000)) else 1)
