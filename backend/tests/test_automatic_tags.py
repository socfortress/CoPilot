"""Automatic tags (#1434): the software Wazuh's inventory says an agent runs, as tags beside people's.

Real routers, a real in-memory database and real request parsing, on test_agent_asset_context's harness.
The Wazuh indexer is ``inventory_support.FakeInventory``, which ``e2e/automatic_tags_indexer_e2e.py``
compares with a real OpenSearch.

Pinned here:
- software counts when it runs, never because it is installed or its service exists; an agent that reports
  no services is judged by its ports; names that only look alike don't count;
- each tag says what it's based on, with nothing in it that an endpoint could hide or make up;
- an agent that couldn't be fully checked says so, and so does one not checked for some hours;
- a tag stays until the agent has reported on 7 different days without the software; days it was offline,
  or its inventory had gaps, don't count;
- an inventory that can't be read completely changes nothing;
- an agent's documents carry its Wazuh id and its host name; when two agents or two Wazuh clusters answer
  to both, nothing is guessed;
- a tag shows only while the agent has the customer it was found for;
- the tag filter finds both kinds; portal users see no tags and can't filter by them;
- Detect Agents goes by these tags, for the caller's customers only.

MySQL's locks, and 25,000 agents: ``e2e/automatic_tags_mysql_e2e.py``.

Run with: cd backend && python -m pytest tests/test_automatic_tags.py
"""

import asyncio
from datetime import datetime
from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import OperationalError

from app.agents.asset_context.services import asset_context as svc
from app.agents.asset_context.services import automatic_tags
from app.agents.asset_context.services import inventory as inventory_service
from app.agents.asset_context.utils import software as rules
from app.agents.asset_context.utils.software import Inventory
from app.agents.asset_context.utils.software import describe
from app.agents.asset_context.utils.software import find_software
from app.agents.asset_context.utils.software import inventory_status
from app.agents.asset_context.utils.software import listens_on_network
from app.agents.sca.models.sca_package_registry import SCA_PACKAGE_REGISTRY
from app.agents.sca.schema.sca import ScaPoliciesIndexResponse
from app.agents.sca.services import sca as sca_service
from app.agents.vulnerabilities.services import findings
from app.db.universal_models import AgentAutomaticTag
from app.db.universal_models import AgentInventoryCheck
from app.db.universal_models import Agents
from app.schedulers.services import refresh_automatic_tags as job
from tests import test_agent_asset_context as single
from tests.inventory_support import FakeInventory
from tests.inventory_support import host
from tests.test_agent_asset_context import alert_with
from tests.test_agent_asset_context import as_user
from tests.test_agent_asset_context import move
from tests.test_agent_asset_context import rows
from tests.test_agent_asset_context import save
from tests.test_agent_asset_context import tag

# row id, agent id, host name, customer, Velociraptor client id
FLEET = [
    (1, "001", "web-01", "ACME", None),
    (2, "002", "dc01", "ACME", None),
    (3, "001", "db-eu", "GLOBEX", None),  # another manager's 001
    (4, "005", "dc01", "GLOBEX", None),  # another customer's dc01
    (5, "006", "orphan", None, None),
]
IIS = ("web-server", "IIS")
NGINX = ("web-server", "NGINX")
POSTGRESQL = ("database", "PostgreSQL")
SQL_SERVER = ("database", "SQL Server")
MYSQL = ("database", "MySQL")
MARIADB = ("database", "MariaDB")
DC = ("domain-controller", "")

WEB = host("001", "web-01", running=["W3SVC"], listening=[("System", "0.0.0.0", 80), ("System", "::", 80)])
WEB_STOPPED = host("001", "web-01", stopped=["W3SVC"])
ACME_DC = host("002", "dc01", running=["NTDS", "DNS"], listening=[("lsass.exe", "0.0.0.0", 88), ("lsass.exe", "0.0.0.0", 389)])
GLOBEX_DB = host("001", "db-eu", "debian", running=["postgresql@16-main"], listening=[("postgres", "127.0.0.1", 5432)])
GLOBEX_DC = host("005", "dc01", running=["NTDS"])


class World:
    """The app over a fleet, at a time of the test's choosing."""

    def __init__(self, client, db):
        self.client, self.db = client, db
        self.now = datetime(2026, 12, 8, 10, 0)

    async def refresh(self, *hosts, seen=True, **problems):
        """One run of the job. ``seen``: whether the agents have reported by now."""
        if seen:
            async with self.db.factory() as s:
                for agent in (await s.execute(Agents.__table__.select())).all():
                    (await s.get(Agents, agent.id)).wazuh_last_seen = self.now
                await s.commit()
        fake = self.indexer = FakeInventory(*hosts, **problems)

        async def connect(name):
            return fake

        with patch.object(findings, "create_wazuh_indexer_client_async", connect):
            async with self.db.factory() as s:
                return await automatic_tags.refresh(s, self.now)

    async def get(self, path, who="ana"):
        answer = await self.client.get(path, headers=as_user(who))
        assert answer.status_code == 200, answer.text
        return answer.json()

    async def context(self, agent_id, who="ana"):
        return (await self.get(f"/agents/{agent_id}/asset-context", who))["asset_context"]

    async def summaries(self, who="admin"):
        """Each listed agent's automatic tags and inventory state."""
        listed = (await self.get("/agents/asset-context/summaries", who))["summaries"]
        return {(s["hostname"], s["customer_code"]): (tags_of(s), s["inventory"]) for s in listed}

    async def tagged(self, query, who="admin"):
        return sorted(agent["id"] for agent in (await self.get(f"/agents?tag={query}", who))["agents"])

    async def stored(self):
        """Every stored tag: agent row, customer, key and value, days missing."""
        return sorted(
            (row.agent_row_id, row.customer_code, row.tag_key, row.tag_value, row.missing_days)
            for row in await rows(self.db, AgentAutomaticTag)
        )


def call(scenario, fleet=FLEET):
    async def _inner(client, db):
        world = World(client, db)
        with patch.object(svc, "now_utc", lambda: world.now):
            return await scenario(world)

    with patch.object(single, "AGENTS", fleet):
        return single.call(_inner)


def tags_of(agent):
    return [(tag["key"], tag["value"]) for tag in agent["automatic_tags"]]


def found(*running, platform="windows", listeners=(), packages=(), **more):
    """What is found on an agent with these services running."""
    everywhere = "RpcSs" if platform == "windows" else "systemd-journald"
    inventory = Inventory(platform=platform, services=[everywhere, *running], listeners=list(listeners), packages=list(packages), **more)
    return find_software(inventory)


# --- what counts ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expected", "services"),
    [
        (DC, ["NTDS", "samba-ad-dc"]),
        (SQL_SERVER, ["MSSQLSERVER", "MSSQL$SQLEXPRESS", "mssql-server"]),
        (MYSQL, ["MySQL80", "MySQL", "mysql", "mysqld", "mysqld@replica01"]),
        (MARIADB, ["MariaDB", "mariadb", "mariadb@main"]),
        (POSTGRESQL, ["postgresql-x64-17", "postgresql@16-main", "postgresql-16", "postgresql"]),
        (("database", "Oracle"), ["OracleServiceORCL"]),
        (("database", "MongoDB"), ["MongoDB", "mongod"]),
        (IIS, ["W3SVC"]),
        (("web-server", "Apache"), ["apache2", "httpd", "Apache2.4", "apache2@site"]),
        (NGINX, ["nginx"]),
        (("app-server", "Tomcat"), ["Tomcat9", "tomcat10", "tomcat"]),
        (("dns-server", ""), ["DNS", "named", "bind9"]),
        (("dhcp-server", ""), ["DHCPServer", "isc-dhcp-server", "kea-dhcp4-server"]),
        (("mail-server", "Exchange"), ["MSExchangeTransport"]),
        (("certificate-authority", ""), ["CertSvc"]),
        (("virtualization-host", "Hyper-V"), ["vmms"]),
        (("container-host", "Docker"), ["docker"]),
    ],
)
def test_a_running_service_is_enough(expected, services):
    for service in services:
        assert list(found(service)) == [expected], service


@pytest.mark.parametrize(
    "service",
    [
        "lighttpd",  # Detect Agents used to take it for Apache: it contains "httpd"
        "MSSQL$MICROSOFT##WID",  # Windows' own internal database
        "SQLWriter",
        "SQLBrowser",
        "SQLSERVERAGENT",
        "Dnscache",  # the DNS client
        "Dhcp",  # the DHCP client
        "systemd-resolved",
        "mysqld_exporter",
        "postgres_exporter",
        "nginx-debug",
        "WAS",
        "vmcompute",
        "com.docker.service",  # Docker Desktop
        "containerd",
    ],
)
def test_names_that_only_look_alike_don_t_count(service):
    assert found(service) == {}


def test_every_kind_of_tag_in_the_list_is_covered_above():
    covered = {case[0] for case in test_a_running_service_is_enough.pytestmark[0].args[1]}
    assert covered == {software.tag for software in rules.SOFTWARE}


def test_without_services_the_ports_decide():
    old_agent = Inventory(platform="windows", has_ports=True)
    old_agent.listeners = [("sqlservr.exe", "0.0.0.0", 1433), ("lsass.exe", "0.0.0.0", 88), ("lsass.exe", "0.0.0.0", 389)]
    assert inventory_status(old_agent) == rules.NO_SERVICES
    assert list(find_software(old_agent)) == [DC, SQL_SERVER]
    # A workstation's lsass.exe and System hold ports too: one of a domain controller's isn't enough, and
    # port 80 isn't IIS's alone.
    old_agent.listeners = [("lsass.exe", "0.0.0.0", 49664), ("lsass.exe", "0.0.0.0", 88), ("System", "0.0.0.0", 80)]
    assert find_software(old_agent) == {}


@pytest.mark.parametrize(
    ("packages", "expected"),
    [
        ([("mariadb-server", "1:10.3.39")], [MARIADB]),  # up to 10.4 its process is mysqld
        ([("mysql-server", "8.0.46")], [MYSQL]),
        ([], [MYSQL]),
        ([("mysql-server", "8.0.46"), ("mariadb-server", "1:10.11.6")], [MYSQL]),
    ],
)
def test_an_older_mariadb_answers_to_mysql_s_names(packages, expected):
    assert list(found("mysqld", platform="centos", listeners=[("mysqld", "0.0.0.0", 3306)], packages=packages)) == expected


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("9.9.9.9", True),
        ("10.0.0.5", False),
        ("100.64.0.7", False),  # a provider's shared range
        ("169.254.1.1", False),
        ("203.0.113.9", False),  # documentation
        ("224.0.0.251", False),
        ("2001:4860:4860::8888", False),  # IPv6: every machine has one
        (None, False),
    ],
)
def test_only_a_public_ipv4_address_counts(address, public):
    assert rules.is_public_ipv4(address) is public


# --- what a tag says ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("software", "services", "listeners", "packages", "sentence"),
    [
        (
            POSTGRESQL,
            ["postgresql-x64-17"],
            [("postgres.exe", "0.0.0.0", 5432), ("postgres.exe", "::", 5432)],
            [("PostgreSQL 17", "17.12-1")],
            "PostgreSQL 17.12: postgresql-x64-17 is running and listens on port 5432",
        ),
        (
            MARIADB,
            ["mariadb"],
            [("mariadbd", "127.0.0.1", 3306)],
            [("mariadb-server", "1:10.11.6-0+deb12u1")],
            "MariaDB 10.11.6: mariadb is running and listens on port 3306, on this machine only",
        ),
        (
            # A year says more than 16.0.1000.6, which stays through every update.
            SQL_SERVER,
            ["MSSQLSERVER", "MSSQL$SQLEXPRESS"],
            [("sqlservr.exe", "0.0.0.0", 1433), ("sqlservr.exe", "127.0.0.1", 1434)],
            [("SQL Server 2022 Database Engine Services", "16.0.1000.6")],
            "SQL Server 2022: MSSQL$SQLEXPRESS and MSSQLSERVER are running and listen on port 1433",
        ),
        (
            # Two versions installed, and nothing says which one runs.
            POSTGRESQL,
            ["postgresql@16-main"],
            [],
            [("postgresql-15", "15.9"), ("postgresql-16", "16.5")],
            "PostgreSQL: postgresql@16-main is running",
        ),
        (
            ("container-host", "Docker"),
            ["docker"],
            [("docker-proxy", "0.0.0.0", port) for port in (80, 443, 8080, 8443, 9000, 9443, 9999)],
            [],
            "Docker: docker is running and listens on ports 80, 443, 8080, 8443, 9000 and 2 more",
        ),
        (
            DC,
            [],
            [("lsass.exe", "0.0.0.0", 88), ("lsass.exe", "0.0.0.0", 389), ("lsass.exe", "0.0.0.0", 49664)],
            [],
            "Domain controller: lsass.exe listens on ports 88 and 389",
        ),
        (IIS, ["W3SVC"], [], [], "IIS: W3SVC is running"),
    ],
)
def test_a_tag_says_what_it_is_based_on(software, services, listeners, packages, sentence):
    evidence = found(*services, listeners=listeners, packages=packages)[software]
    assert describe(*software, evidence) == sentence


def test_a_public_address_names_the_ports_that_listen_on_it():
    evidence = found(public_addresses=["9.9.9.9"], public_ports=[443, 22])[rules.PUBLIC_IP]
    assert describe(*rules.PUBLIC_IP, evidence) == "Public IP: 9.9.9.9 is on a network card, and ports 22 and 443 listen on it"
    assert rules.PUBLIC_IP not in found(public_addresses=["9.9.9.9"]) and rules.PUBLIC_IP not in found(public_ports=[22])


def test_missing_software_is_described_in_the_past():
    evidence = found("W3SVC", listeners=[("System", "0.0.0.0", 80)])[IIS]
    sentence = "IIS: W3SVC was running and listened on port 80. Not found on the last {} the agent reported; the tag goes after 7 days"
    assert describe(*IIS, evidence, 1) == sentence.format("day")
    assert describe(*IIS, evidence, 3) == sentence.format("3 days")


def test_software_that_answers_only_its_own_machine_is_told_apart():
    def answers_others(*addresses):
        return listens_on_network(found("mariadb", listeners=[("mariadbd", address, 3306) for address in addresses])[MARIADB])

    assert answers_others("0.0.0.0") and answers_others("127.0.0.1", "10.0.0.5") and answers_others("::")
    assert not answers_others("127.0.0.1", "::1") and not answers_others("::ffff:127.0.0.1")
    assert answers_others() is None  # no port seen


def test_an_endpoint_can_t_hide_or_invent_anything_in_a_tag():
    name = "postgresql-‮<b>evil</b>​\n" + "x" * 200
    ((software, evidence),) = found(name, packages=[("postgresql-16", "16.5<script>")]).items()
    assert software == POSTGRESQL  # the tag itself only ever comes from the list
    assert evidence["services"] == ["postgresql-bevil/b " + "x" * (rules.NAME_MAX - 19)] and evidence["version"] == "16.5"
    many = found(*(f"postgresql-{n}" for n in range(40)))[POSTGRESQL]
    assert len(many["services"]) == rules.NAMES_MAX


# --- reading the inventory ------------------------------------------------------------------------


def test_only_the_listed_software_is_asked_for():
    async def scenario(world):
        await world.refresh(WEB, GLOBEX_DB)
        return world.indexer

    indexer = call(scenario)
    assert indexer.closed
    for kind in ("services", "packages"):
        for body in indexer.bodies(kind):
            assert "regexp" in str(body["query"]), kind
    read = [hit for body in indexer.bodies("ports") for hit in indexer.clients["ports"].indexer._select(body) if "aggs" not in body]
    assert {doc["process"]["name"] for doc in read} == {"System", "postgres"}  # no svchost.exe, sshd, or anyone's connections


def test_a_pattern_is_short_enough_for_the_indexer():
    patterns = [rules.ALWAYS_RUNNING]
    patterns += [pattern for software in rules.SOFTWARE for pattern in (software.services, software.processes, software.packages)]
    assert max(len(pattern) for pattern in patterns) < 1000  # index.max_regex_length


@pytest.mark.parametrize("problem", ["unreadable", "cut_short"])
@pytest.mark.parametrize("kind", ["system", "services", "ports", "packages", "networks"])
def test_an_inventory_that_can_t_be_read_completely_changes_nothing(problem, kind):
    async def scenario(world):
        everything = (WEB, ACME_DC, GLOBEX_DB, GLOBEX_DC, host("900", "gateway", "debian", packages=[("nginx", "1"), ("apache2", "2")]))
        public = [host(f"90{n}", f"gateway{n}", "debian", addresses=["9.9.9.9", "8.8.8.8"]) for n in range(2)]
        await world.refresh(*everything, *public)
        before = await world.stored(), await world.summaries()
        world.now += timedelta(hours=1)
        with patch.object(inventory_service, "EXPORT_BATCH", 1), pytest.raises(Exception) as caught:
            await world.refresh(WEB_STOPPED, *everything[1:], *public, **{problem: kind})
        return before, (await world.stored(), await world.summaries()), caught.value

    before, after, error = call(scenario)
    assert before == after and len(before[0]) == 5
    assert isinstance(error, ConnectionError if problem == "unreadable" else findings.IncompleteExport)


def test_the_job_never_raises():
    async def failing(session):
        raise ConnectionError("no indexer")

    with patch.object(job, "refresh", failing):
        assert asyncio.run(job.refresh_automatic_tags()) is None


# --- how far an agent could be checked ------------------------------------------------------------


def test_an_agent_that_couldn_t_be_fully_checked_says_so():
    fleet = [(n, f"00{n}", name, "ACME", None) for n, name in enumerate(("full", "older", "silent", "mac", "new"), start=1)]

    async def scenario(world):
        hosts = [
            host("001", "full", running=["NTDS"]),
            host("002", "older", reports_services=False, listening=[("sqlservr.exe", "0.0.0.0", 1433)]),
            host("004", "mac", "darwin", reports_services=False),
        ]
        run = await world.refresh(*hosts)
        fresh = await world.summaries()
        page = {agent_id: (await world.context(agent_id))["inventory"] for agent_id in ("001", "002", "003", "004")}
        world.now += timedelta(hours=2, minutes=59)
        still = await world.summaries()
        world.now += timedelta(minutes=2)
        return run, fresh, page, still, await world.summaries(), await world.context("001")

    run, fresh, page, still, later, context = call(scenario, fleet)
    assert (run.agents, run.incomplete, run.added, run.failed) == (5, 3, 2, 0)
    assert (
        fresh
        == still
        == {
            ("full", "ACME"): ([DC], None),
            ("older", "ACME"): ([SQL_SERVER], "no_services"),
            ("silent", "ACME"): ([], "none"),
            ("new", "ACME"): ([], "none"),
        }
    )
    assert page == {"001": "full", "002": "no_services", "003": "none", "004": "full"}
    # The job has stopped, or the indexer doesn't answer: nobody can say what runs now.
    assert {state for _tags, state in later.values()} == {"unchecked"} and len(later) == 5
    assert (context["inventory"], context["inventory_checked_at"]) == ("unchecked", "2026-12-08T10:00:00+00:00")


def test_an_agent_not_checked_yet_and_one_without_a_customer():
    async def scenario(world):
        before = await world.summaries()
        await world.refresh(host("006", "orphan", running=["NTDS"]))
        return before, await world.context("006", "admin"), await rows(world.db, AgentInventoryCheck), await world.stored()

    before, orphan, checks, stored = call(scenario)
    assert len(before) == 4 and {state for _tags, state in before.values()} == {"unchecked"}
    assert (orphan["inventory"], orphan["automatic_tags"], stored) == (None, [], [])
    assert {check.agent_row_id for check in checks} == {1, 2, 3, 4}


# --- software that is gone ------------------------------------------------------------------------


def test_a_tag_goes_once_the_agent_has_reported_on_7_days_without_the_software():
    async def scenario(world):
        await world.refresh(WEB)
        seen = []
        for _day in range(7):
            world.now += timedelta(days=1)
            for _run in range(3):  # a day counts once, however often the job runs
                await world.refresh(WEB_STOPPED)
                world.now += timedelta(minutes=30)
            (evidence,) = [tag["evidence"] for tag in (await world.context("001"))["automatic_tags"]] or [None]
            seen.append(evidence)
        return seen, await world.stored()

    seen, stored = call(scenario)
    assert seen[0].endswith("Not found on the last day the agent reported; the tag goes after 7 days")
    assert "the last 6 days" in seen[5]
    assert (seen[6], stored) == (None, [])


def test_software_found_again_starts_the_count_over():
    async def scenario(world):
        await world.refresh(WEB)
        for _day in range(6):
            world.now += timedelta(days=1)
            await world.refresh(WEB_STOPPED)
        almost = await world.stored()
        world.now += timedelta(days=1)
        await world.refresh(WEB)
        again = (await world.context("001"))["automatic_tags"]
        world.now += timedelta(days=1)
        await world.refresh(WEB_STOPPED)
        return almost, again, await world.stored()

    almost, (again,), later = call(scenario)
    assert almost == [(1, "ACME", *IIS, 6)]
    assert (again["missing_days"], again["found_at"]) == (0, "2026-12-08T10:00:00+00:00")  # found since the first run
    assert again["evidence"] == "IIS: W3SVC is running and listens on port 80"
    assert later == [(1, "ACME", *IIS, 1)]


def test_days_the_agent_was_offline_or_its_inventory_had_gaps_don_t_count():
    web = host("001", "web-01", running=["W3SVC"], listening=[("sqlservr.exe", "0.0.0.0", 1433)], addresses=["9.9.9.9"])
    no_services = host("001", "web-01", reports_services=False)
    no_ports = {**host("001", "web-01"), "ports": []}
    no_addresses = {**host("001", "web-01"), "networks": []}

    async def scenario(world):
        await world.refresh(web)
        counted = {}
        for name, hosts, seen in (
            ("offline", [WEB_STOPPED], False),
            ("no inventory", [], True),
            ("no services", [no_services], True),
            ("no ports", [no_ports], True),
            ("no addresses", [no_addresses], True),
        ):
            world.now += timedelta(days=1)
            await world.refresh(*hosts, seen=seen)
            counted[name] = {key: missing for _row, _customer, key, _value, missing in await world.stored()}
        return counted

    assert call(scenario) == {
        "offline": {"web-server": 0, "database": 0, "public-ip": 0},
        "no inventory": {"web-server": 0, "database": 0, "public-ip": 0},
        "no services": {"web-server": 0, "database": 1, "public-ip": 1},  # its ports say so
        "no ports": {"web-server": 1, "database": 1, "public-ip": 1},
        "no addresses": {"web-server": 2, "database": 2, "public-ip": 1},
    }


# --- whose the documents are ----------------------------------------------------------------------


def test_customers_sharing_an_agent_id_or_a_host_name_get_their_own_tags():
    async def scenario(world):
        await world.refresh(WEB, ACME_DC, GLOBEX_DB, host("005", "dc01", running=["CertSvc"]), host("001", "dc01", running=["nginx"]))
        return await world.stored()

    assert call(scenario) == [
        (1, "ACME", *IIS, 0),
        (2, "ACME", "dns-server", "", 0),
        (2, "ACME", *DC, 0),
        (3, "GLOBEX", *POSTGRESQL, 0),
        (4, "GLOBEX", "certificate-authority", "", 0),
    ]


def test_documents_that_fit_two_agents_are_nobody_s():
    twins = [(1, "001", "web-01", "ACME", None), (2, "001", "web-01", "GLOBEX", None), (3, "003", "dc01", "ACME", None)]
    orphaned = [(1, "001", "web-01", "ACME", None), (2, "001", "web-01", None, None)]

    async def scenario(world):
        await world.refresh(WEB, host("003", "dc01", running=["NTDS"]))
        return await world.summaries()

    assert call(scenario, twins) == {
        ("web-01", "ACME"): ([], "ambiguous"),
        ("web-01", "GLOBEX"): ([], "ambiguous"),
        ("dc01", "ACME"): ([DC], None),
    }
    assert call(scenario, orphaned) == {("web-01", "ACME"): ([], "ambiguous")}


def test_two_wazuh_clusters_reporting_the_same_agent_change_nothing():
    async def scenario(world):
        await world.refresh(WEB)
        world.now += timedelta(days=1)
        await world.refresh(WEB_STOPPED, host("001", "web-01", running=["nginx"], cluster="another-manager"))
        return (await world.summaries("ana"))[("web-01", "ACME")], await world.stored()

    assert call(scenario) == (([IIS], "ambiguous"), [(1, "ACME", *IIS, 0)])


def test_an_agent_that_changes_customer_keeps_only_what_is_found_again():
    async def scenario(world):
        await world.refresh(host("001", "web-01", running=["W3SVC", "nginx"]))
        await move(world.db, 1, "GLOBEX")
        moved = await world.tagged("web-server"), await world.summaries(), await world.get("/agents/asset-context/options", "gina")
        world.now += timedelta(hours=1)
        await world.refresh(host("001", "web-01", running=["W3SVC"]))
        return (
            moved,
            await world.stored(),
            await world.get("/agents/asset-context/options", "gina"),
            await rows(world.db, AgentAutomaticTag),
        )

    (filtered, listed, options), stored, later, (kept,) = call(scenario)
    assert filtered == [] and listed.get(("web-01", "GLOBEX")) is None and options["automatic_tags"] == []
    assert stored == [(1, "GLOBEX", *IIS, 0)]  # NGINX was found for ACME, and isn't there now
    assert kept.found_at == datetime(2026, 12, 8, 11, 0)
    assert later["automatic_tags"] == [{"key": "web-server", "values": ["IIS"]}]


# --- where they show ------------------------------------------------------------------------------


def test_automatic_tags_show_beside_people_s():
    async def scenario(world):
        await tag(world.client, "PCI", agent_id="002")
        await world.refresh(WEB, ACME_DC, GLOBEX_DB, GLOBEX_DC)
        alert_id = await alert_with(world.db, [("dc01", "002", None), ("printer", None, None)])
        card = await world.get(f"/incidents/db_operations/alert/{alert_id}/asset-context")
        people = ("admin", "ana", "gina", "ron", "nobody")
        return (
            await world.context("002"),
            card["assets"],
            {who: set(await world.summaries(who)) for who in people},
            {who: (await world.get("/agents/asset-context/options", who))["automatic_tags"] for who in ("ana", "gina", "nobody")},
            (await world.get("/agents/asset-context/options"))["tags"],
        )

    page, (dc, printer), listed, options, people_s = call(scenario)
    assert [tag["key"] for tag in page["tags"]] == ["PCI"]
    assert (
        page["automatic_tags"]
        == dc["automatic_tags"]
        == [
            {
                "key": "dns-server",
                "value": "",
                "evidence": "DNS server: DNS is running",
                "found_at": "2026-12-08T10:00:00+00:00",
                "missing_days": 0,
            },
            {
                "key": "domain-controller",
                "value": "",
                "evidence": "Domain controller: NTDS is running and listens on ports 88 and 389",
                "found_at": "2026-12-08T10:00:00+00:00",
                "missing_days": 0,
            },
        ]
    )
    assert printer["automatic_tags"] == []
    acme, globex = {("web-01", "ACME"), ("dc01", "ACME")}, {("db-eu", "GLOBEX"), ("dc01", "GLOBEX")}
    assert listed == {"admin": acme | globex, "ana": acme, "gina": globex, "ron": acme, "nobody": set()}
    assert options == {
        "ana": [{"key": "dns-server", "values": []}, {"key": "domain-controller", "values": []}, {"key": "web-server", "values": ["IIS"]}],
        "gina": [{"key": "database", "values": ["PostgreSQL"]}, {"key": "domain-controller", "values": []}],
        "nobody": [],
    }
    assert people_s == [{"key": "PCI", "values": []}]  # suggestions for the tags people add


def test_the_tag_filter_finds_both_kinds():
    async def scenario(world):
        await tag(world.client, "database", "Access", agent_id="002")
        await world.refresh(WEB, ACME_DC, GLOBEX_DB)
        queries = ("database", "DATABASE%3Dpostgresql", "database%3DAccess", "web-server&tag=dns-server", "dns-server&tag=database", "nope")
        return {query: await world.tagged(query) for query in queries}, await world.tagged("database", "ana")

    assert call(scenario) == (
        {
            "database": [2, 3],
            "DATABASE%3Dpostgresql": [3],
            "database%3DAccess": [2],
            "web-server&tag=dns-server": [],
            "dns-server&tag=database": [2],
            "nope": [],
        },
        [2],
    )


def test_portal_users_see_no_tags_and_can_t_filter_by_them():
    async def scenario(world):
        await world.refresh(ACME_DC)
        answers = [await world.client.get(f"/agents{query}", headers=as_user("jane")) for query in ("?tag=domain-controller", "?tag=x", "")]
        portal = await world.client.get("/customer_portal/agents/002/asset-context", headers=as_user("jane"))
        refused = [
            await world.client.get(f"/agents/{path}", headers=as_user("jane")) for path in ("asset-context/summaries", "002/asset-context")
        ]
        return answers, portal, refused

    (tagged, unknown, listed), portal, refused = call(scenario)
    assert tagged.status_code == unknown.status_code == 403 and tagged.json() == unknown.json()
    assert listed.status_code == portal.status_code == 200
    assert "domain-controller" not in listed.text + portal.text and "automatic" not in listed.text + portal.text
    assert [answer.status_code for answer in refused] == [403, 403]


def test_people_change_nothing_about_automatic_tags():
    async def scenario(world):
        await world.refresh(ACME_DC)
        await save(world.client)
        await tag(world.client, "domain-controller")  # the same name, added by a person
        both = await world.context("002")
        (mine,) = both["tags"]
        await world.client.delete(f"/agents/002/asset-context/tags/{mine['id']}", headers=as_user("ana"))
        cleared = await world.client.delete("/agents/002/asset-context", headers=as_user("ana"))
        return both, cleared.json()["asset_context"]

    both, cleared = call(scenario)
    assert both["automatic_tags"] == cleared["automatic_tags"] and len(both["automatic_tags"]) == 2
    assert (cleared["tags"], cleared["role"]) == ([], None)


# --- Detect Agents --------------------------------------------------------------------------------


def test_detect_agents_goes_by_the_tags_of_the_caller_s_agents():
    async def no_policies():
        return ScaPoliciesIndexResponse(policies=[], total=0, success=True, message="")

    async def scenario(world):
        lighttpd = host("002", "dc01", "debian", running=["lighttpd", "mariadb"], packages=[("lighttpd", "1.4"), ("apache2-utils", "2.4")])
        await world.refresh(WEB, lighttpd, host("001", "db-eu", "debian", running=["mysql"]))
        with patch.object(sca_service, "fetch_sca_policies_index", no_policies):
            found = {}
            for who in ("admin", "ana", "gina", "nobody"):
                for key in ("iis", "mysql", "apache"):
                    answer = await world.get(f"/sca/packages/registry/{key}/agents", who)
                    found[(who, key)] = [(m["agent_name"], m["customer_code"], m["software"]) for m in answer["matched_agents"]]
                    assert answer["total"] == len(answer["matched_agents"])
                    found[who] = answer["not_fully_checked"]
        portal = await world.client.get("/sca/packages/registry/iis/agents", headers=as_user("jane"))
        return found, answer, portal.status_code, (await world.get("/sca/packages/registry"))["entries"]

    found, answer, portal, registry = call(scenario)
    iis, mariadb, mysql = [("web-01", "ACME", "IIS")], [("dc01", "ACME", "MariaDB")], [("db-eu", "GLOBEX", "MySQL")]
    assert {who: [found[(who, key)] for key in ("iis", "mysql")] for who in ("admin", "ana", "gina", "nobody")} == {
        "admin": [iis, mariadb + mysql],
        "ana": [iis, mariadb],
        "gina": [[], mysql],
        "nobody": [[], []],
    }
    assert [found[(who, "apache")] for who in ("admin", "ana", "gina")] == [[], [], []]
    assert [found[who] for who in ("admin", "ana", "gina", "nobody")] == [1, 0, 1, 0]  # GLOBEX's dc01 sent no inventory
    assert portal == 403
    assert {entry["key"]: entry["tags"] for entry in registry}["mysql"] == ["database=MySQL", "database=MariaDB"]


def test_detect_agents_looks_for_tags_that_exist():
    wanted = {tag for entry in SCA_PACKAGE_REGISTRY.values() for tag in entry.tags}
    assert wanted <= {software.tag for software in rules.SOFTWARE}


# --- writing --------------------------------------------------------------------------------------


def test_the_statements_don_t_grow_with_the_agents():
    def statements(agents):
        fleet = [(n, f"{n:03}", f"web-{n}", "ACME", None) for n in range(1, agents + 1)]
        hosts = [host(f"{n:03}", f"web-{n}", running=["W3SVC", "DNS"]) for n in range(1, agents + 1)]

        async def scenario(world):
            counts = []
            for _run in range(2):
                seen = []
                listener = lambda *args: seen.append(args[2])  # noqa: E731
                event.listen(world.db.engine.sync_engine, "before_cursor_execute", listener)
                await world.refresh(*hosts, seen=False)
                event.remove(world.db.engine.sync_engine, "before_cursor_execute", listener)
                counts.append(len(seen))
                world.now += timedelta(minutes=30)
            return counts, await world.stored()

        counts, stored = call(scenario, fleet)
        assert len(stored) == 2 * agents
        return counts

    assert statements(3) == statements(60)
    assert statements(3)[1] <= 4  # nothing new: read the agents, their tags and checks, stamp the checks


@pytest.mark.parametrize(
    ("error", "left"),
    [
        (IntegrityError("INSERT", {}, Exception("another replica wrote it")), True),
        (OperationalError("SELECT", {}, Exception(1205, "Lock wait timeout exceeded")), True),
        (OperationalError("INSERT", {}, Exception(1146, "Table doesn't exist")), False),
    ],
)
def test_agents_another_change_holds_wait_for_the_next_run(error, left):
    async def scenario(world):
        write, calls = automatic_tags._write, []

        async def first_chunk_fails(changes, now, session):
            calls.append([change.agent.id for change in changes])
            if len(calls) == 1:
                raise error
            return await write(changes, now, session)

        with patch.object(automatic_tags, "CHUNK", 2), patch.object(automatic_tags, "_write", first_chunk_fails):
            if not left:
                with pytest.raises(OperationalError):
                    await world.refresh(WEB, ACME_DC, GLOBEX_DB, GLOBEX_DC)
                return await world.stored()
            run = await world.refresh(WEB, ACME_DC, GLOBEX_DB, GLOBEX_DC)
        first = await world.stored()
        await world.refresh(WEB, ACME_DC, GLOBEX_DB, GLOBEX_DC)
        return calls, run, first, {row[0] for row in await world.stored()}

    if not left:
        assert call(scenario) == []
        return
    calls, run, first, later = call(scenario)
    assert calls == [[1, 2], [3, 4]] and (run.agents, run.failed, run.added) == (4, 2, 2)
    assert {row[0] for row in first} == {3, 4} and later == {1, 2, 3, 4}


def test_an_agent_that_moved_during_the_run_waits_for_the_next():
    async def scenario(world):
        write = automatic_tags._write

        async def moved_first(changes, now, session):
            await move(world.db, 1, "GLOBEX")
            return await write(changes, now, session)

        with patch.object(automatic_tags, "_write", moved_first):
            run = await world.refresh(WEB, ACME_DC)
        return run, await world.stored()

    run, stored = call(scenario)
    assert run.added == 2 and {row[0] for row in stored} == {2}
