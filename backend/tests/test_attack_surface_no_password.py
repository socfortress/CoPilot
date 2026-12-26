"""What anyone can use without a password (#1468): what real services answered copilot-easm with and without one, what the
exposure rules make of it, and how that becomes findings, news and an end of them over several nights.

The answers were recorded with Nmap 7.993 and 7.95, and are cut to what matters here. The rest of the rules is in
``test_attack_surface_exposure.py``.
"""

import pytest

from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services import details
from app.attack_surface.services import exposure
from app.attack_surface.services.exposure import CLEAR
from app.attack_surface.services.exposure import UNKNOWN
from app.attack_surface.services.exposure import Found
from app.attack_surface.utils import opensearch
from tests.attack_surface_runner import _script_records
from tests.attack_surface_runner import guessed
from tests.attack_surface_runner import port
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import run_scans
from tests.test_attack_surface_news import EXPOSURES
from tests.test_attack_surface_news import HOST
from tests.test_attack_surface_news import NEW
from tests.test_attack_surface_news import SERVICES
from tests.test_attack_surface_news import block
from tests.test_attack_surface_news import moved_in
from tests.test_attack_surface_nights import company


def answering(said, script, output="", data=None, **more):
    """A port that a script got something from."""
    return {**said, "scripts": {**said["scripts"], script: {"output": output, "data": data, **more}}}


def refusing(said, script, error):
    """The same script when it got an error. The runner calls that failed."""
    return answering(said, script, f"  ERROR: {error}", outcome="failed", reason="error_output")


def web(said, status, *lines):
    """What a server said to Nmap's plain web request, when Nmap couldn't tell what it is."""
    page = "".join(f"\n    {line}" for line in (f"HTTP/1.0 {status}", *lines))
    return answering(said, opensearch.ANSWERS, f"  GetRequest: {page}", {"HTTPOptions": "\n    HTTP/1.0 200 OK", "GetRequest": page})


NO_ANSWER = "Failed to send request to server: TIMEOUT"
INFO, STATS, STATUS, SETTINGS = "redis-info", "memcached-info", "mongodb-info", {"Uptime": "126 seconds", "Authentication": "no"}

_REDIS = port("redis", product="Redis key-value store")
REDIS = answering(port("redis", product="Redis key-value store", version="7.4.11", extrainfo="64 bits"), INFO, "", {"Version": "7.4.11"})
REDIS_ASKS = refusing(_REDIS, INFO, "Authentication required")
#: Without a password, but for itself only.
REDIS_PROTECTED = refusing(guessed("redis"), INFO, "-DENIED Redis is running in protected mode because protected mode is enabled")
REDIS_ALLOWS_LITTLE = refusing(_REDIS, INFO, "-NOPERM User default has no permissions to run the 'info' command")
#: What it says to those that it would let in, or to everyone.
REDIS_IS_FULL = refusing(_REDIS, INFO, "-ERR max number of clients reached")
REDIS_IS_BUSY = refusing(_REDIS, INFO, "-BUSY Redis is busy running a script. You can only call SCRIPT KILL or SHUTDOWN NOSAVE.")

MEMCACHED = answering(port("memcached", product="Memcached", version="1.6.47", extrainfo="uptime 126 seconds"), STATS, "", SETTINGS)
MEMCACHED_SASL = refusing(guessed("memcache"), STATS, NO_ANSWER)
_SAID = "\n    CLIENT_ERROR unauthenticated"
MEMCACHED_ASKS = answering(MEMCACHED_SASL, opensearch.ANSWERS, f"  GetRequest, Memcache: {_SAID}", {"GetRequest, Memcache": _SAID})

_BUILD = "\n  MongoDB Build info\n    buildEnvironment\n      target_arch = x86_64\n    ok = 1.0\n    version = 4.4.30\n  Server status"
_ANSWERED = f"{_BUILD}\n    uptime = 126.0\n    transactions\n      currentActive = 0\n      currentOpen = 0\n    ok = 1.0"
_REFUSED = f"{_BUILD}\n    codeName = Unauthorized\n    code = 13\n    errmsg = command serverStatus requires authentication\n    ok = 0.0"
_TOO_OLD = f"{_BUILD}\n    ok = 0.0\n    code = 352\n    errmsg = Unsupported OP_QUERY command: serverStatus. The client driver may"
_CUT_OFF = "Got error converting from bson: Failed to parse element: Script execution exceeded time limit."
#: Nmap's word for a MongoDB that it knows by its answer to a web request, with or without a password.
_BY_THE_WEB = "3.6 after 3.6.3, or 3.7.3 or later"


def mongodb(version, status, product="MongoDB 4.4.30"):
    return answering(port("mongodb", product=product, version=version), STATUS, status)


def elasticsearch(version, more, **service):
    return port("http", product="Elasticsearch REST API", version=version, extrainfo=more, **service)


GREETING = (
    '"name" : "node-1",',
    '"cluster_name" : "search",',
    '"cluster_uuid" : "Gny2G9iQQUmfj2hZdn-fKg",',
    '"version" : {',
    '"distribution" : "opensearch",',
    '"number" : "2.19.1",',
    '"lucene_version" : "9.12.1",',
    '"tagline" : "The OpenSearch Project: https://opensearch.org/"',
)
JSON, HEADER = "content-type: application/json; charset=UTF-8", "X-OpenSearch-Version: OpenSearch/3.10.1 (opensearch)"
_GREETING_3 = [line.replace("2.19.1", "3.10.1").replace("9.12.1", "10.6.0") for line in GREETING]
_UNKNOWN = guessed("wap-wsp")
OPENSEARCH = web(_UNKNOWN, "200 OK", JSON, *GREETING)
OPENSEARCH_3 = web(_UNKNOWN, "200 OK", HEADER, JSON, *_GREETING_3)
OPENSEARCH_ASKS = port("http", product="Amazon OpenSearch REST API", extrainfo="Basic auth", tunnel="ssl")
OPENSEARCH_3_ASKS = web(_UNKNOWN, "401 Unauthorized", 'WWW-Authenticate: Basic realm="OpenSearch Security"', HEADER, "Unauthorized")
OPENSEARCH_3_STARTS = web(_UNKNOWN, "503 Service Unavailable", HEADER, "OpenSearch Security not initialized.")


_VNC_TYPES = {"None": 1, "VNC Authentication": 2, "Tight": 16, "TLS": 18, "VeNCrypt": 19}
_VNC_TYPES |= {"None, Anonymous TLS": 257, "None, Server-authenticated TLS": 260, "VNC auth, Server-authenticated TLS": 261}


def vnc(*types, open_to_all=False, **lists):
    """``lists``: the lists of their own that some types come with."""

    def listed(names):
        return [{"name": name, "type": str(_VNC_TYPES[name])} for name in names]

    data = {"Protocol version": "3.8", "Security types": listed(types)}
    data.update({f"{kind} auth subtypes": listed(names) for kind, names in lists.items()})
    warning = {"WARNING": "Server does not require authentication"} if open_to_all else {}
    return answering(port("vnc", product="VNC", extrainfo="protocol 3.8"), "vnc-info", "", {**data, **warning})


DOCKER = port("docker", product="Docker remote API", version="29.10.2", extrainfo="API 1.57", ostype="linux")
#: With client certificates.
DOCKER_ASKS = {**guessed("docker"), "service": {**guessed("docker")["service"], "tunnel": "ssl"}}


def seen(number, said, transport="tcp", row=None):
    """The stored port after a scan that saw this, and what the rules say of it."""
    row = row or AttackSurfaceService(transport=transport, port=number, state="open", first_seen_at=NOW, last_seen_at=NOW)
    scripts = {record["id"]: record for record in _script_records(said["scripts"])}
    told = details.from_scan(row, {"protocol": transport, **said}, scripts, NOW)
    return row, dict(exposure.review(row, scripts, NOW, told.identified))


# --- what each service answers --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "number, said, database, asked",
    [
        pytest.param(6379, REDIS, "Redis", "INFO", id="Redis 7.4 and Valkey 8"),
        pytest.param(11211, MEMCACHED, "Memcached", "stats", id="Memcached 1.6"),
        pytest.param(27017, mongodb("4.4.30", _ANSWERED), "MongoDB", "serverStatus", id="MongoDB 4.4"),
        # Nmap asks for its status on port 27017 alone, and may not get an answer in time. The script asks again.
        pytest.param(27018, mongodb(_BY_THE_WEB, _ANSWERED), "MongoDB", "serverStatus", id="MongoDB on another port"),
        # Its answer is long. A slow scanner doesn't get to the end of it.
        pytest.param(27017, mongodb("4.4.30", _CUT_OFF, "MongoDB"), "MongoDB", "serverStatus", id="MongoDB 4.4, cut off"),
        pytest.param(
            9200,
            elasticsearch("9.2.3", "name: 400dd5c9c726; cluster: docker-cluster; Lucene 10.3.2"),
            "Elasticsearch",
            "GET /",
            id="Elasticsearch 7 to 9",
        ),
        pytest.param(9200, OPENSEARCH, "OpenSearch", "GET /", id="OpenSearch 2"),
        pytest.param(9200, OPENSEARCH_3, "OpenSearch", "GET /", id="OpenSearch 3"),
    ],
)
def test_a_database_that_answers_anyone_is_critical(number, said, database, asked):
    # Wherever it answers.
    for at in (number, 50000):
        row, outcomes = seen(at, said)
        what = {"port": at, "product": row.product, "version": row.version, "database": database}
        assert row.version and outcomes["exposed_database"] == Found("high", what)
        assert outcomes["database_without_password"] == Found("critical", {**what, "answered": asked})


@pytest.mark.parametrize(
    "number, said, outcome",
    [
        pytest.param(6379, REDIS_ASKS, CLEAR, id="Redis"),
        pytest.param(6379, REDIS_PROTECTED, CLEAR, id="Redis in protected mode"),
        pytest.param(6379, REDIS_ALLOWS_LITTLE, CLEAR, id="Redis whose default user may do little"),
        pytest.param(6379, refusing(_REDIS, INFO, NO_ANSWER), UNKNOWN, id="Redis that didn't answer this time"),
        pytest.param(6379, REDIS_IS_FULL, UNKNOWN, id="Redis that is full"),
        pytest.param(6379, REDIS_IS_BUSY, UNKNOWN, id="Redis that is busy"),
        pytest.param(6379, refusing(_REDIS, INFO, "-ERR unknown command 'INFO'"), UNKNOWN, id="Redis without that command"),
        pytest.param(6379, _REDIS, UNKNOWN, id="Redis that wasn't asked"),
        pytest.param(11211, MEMCACHED_ASKS, CLEAR, id="Memcached"),
        # It says nothing at all, so only the port's number is known.
        pytest.param(11211, MEMCACHED_SASL, CLEAR, id="Memcached with SASL"),
        pytest.param(11211, answering(MEMCACHED, STATS, "", {"Authentication": "yes"}), CLEAR, id="Memcached that says it asks"),
        pytest.param(11211, refusing(MEMCACHED, STATS, NO_ANSWER), UNKNOWN, id="Memcached that didn't answer this time"),
        pytest.param(27017, mongodb("4.1.1 - 5.0", _REFUSED), CLEAR, id="MongoDB up to 5.0"),
        pytest.param(27018, mongodb(_BY_THE_WEB, _REFUSED), CLEAR, id="MongoDB on another port"),
        # It answers nobody in the way that Nmap asks, with or without a password.
        pytest.param(27017, mongodb("6.1 or later", _TOO_OLD, "MongoDB 8.0.40"), CLEAR, id="MongoDB since 5.1"),
        pytest.param(27017, mongodb(_BY_THE_WEB, _CUT_OFF), UNKNOWN, id="MongoDB, cut off"),
        pytest.param(27017, mongodb("4.4.30", _BUILD), UNKNOWN, id="MongoDB, cut off before its status"),
        # Nmap takes anything with a version in it for MongoDB there. The script knows better.
        pytest.param(27017, port("mongodb", product="MongoDB", version="1.2.3"), UNKNOWN, id="no MongoDB"),
        pytest.param(9200, elasticsearch("7.0 or later", "Shield plugin; realm: security", tunnel="ssl"), CLEAR, id="Elasticsearch"),
        pytest.param(9200, elasticsearch("", ""), UNKNOWN, id="Elasticsearch that said neither"),
        pytest.param(9200, OPENSEARCH_ASKS, CLEAR, id="OpenSearch 2"),
        pytest.param(9200, OPENSEARCH_3_ASKS, CLEAR, id="OpenSearch 3"),
        pytest.param(9200, OPENSEARCH_3_STARTS, UNKNOWN, id="OpenSearch 3 that isn't ready"),
        # Nmap has no question that tells it of these.
        pytest.param(3306, port("mysql", product="MySQL", version="8.4.0"), CLEAR, id="MySQL"),
        pytest.param(5432, port("postgresql", product="PostgreSQL DB", version="9.6.0 or later"), CLEAR, id="PostgreSQL"),
        pytest.param(5984, port("http", product="CouchDB httpd", version="3.3.3"), CLEAR, id="CouchDB"),
    ],
)
def test_one_that_asks_for_a_password_or_can_t_be_told_is_not(number, said, outcome):
    row, outcomes = seen(number, said)
    assert outcomes["database_without_password"] == outcome
    # It is open to the internet all the same.
    assert outcomes["exposed_database"].severity == ("high" if row.method == "probed" else "medium")


def test_memcached_over_udp():
    # Nmap only knows the port's number, but a UDP port is open because it answered.
    row, outcomes = seen(11211, answering(guessed("memcache"), STATS, "", SETTINGS), "udp")
    assert row.method == "table"
    assert outcomes["exposed_database"] == Found("high", {"port": 11211, "database": "Memcached"})
    assert outcomes["database_without_password"] == Found("critical", {"port": 11211, "database": "Memcached", "answered": "stats"})
    _, outcomes = seen(11211, refusing(guessed("memcache"), STATS, NO_ANSWER), "udp")
    assert (outcomes["exposed_database"].severity, outcomes["database_without_password"]) == ("high", UNKNOWN)
    # Another UDP service is none, and neither is one of the databases there that Nmap can't ask over UDP.
    for number, said in ((11211, port("domain")), (53, port("memcached")), (6379, guessed("redis"))):
        _, outcomes = seen(number, said, "udp")
        assert (outcomes["exposed_database"], outcomes["database_without_password"]) == (CLEAR, CLEAR)


def test_a_screen_that_anyone_can_see_is_critical():
    what = {"port": 5901, "product": "VNC"}
    # The script doesn't warn of the last one.
    with_tls, with_a_certificate = {"VeNCrypt": ["None, Anonymous TLS"]}, {"VeNCrypt": ["None, Server-authenticated TLS"]}
    for said in (vnc("None", open_to_all=True), vnc("VeNCrypt", open_to_all=True, **with_tls), vnc("VeNCrypt", **with_a_certificate)):
        _, outcomes = seen(5901, said)
        assert (outcomes["vnc_without_password"], outcomes["exposed_vnc"]) == (Found("critical", what), Found("high", what))
    # One that Nmap doesn't know, although its script could speak with it.
    unknown = {**vnc("None", open_to_all=True), "service": guessed("vnc")["service"]}
    assert seen(5901, unknown)[1]["vnc_without_password"] == Found("critical", {"port": 5901})
    asks = {"VeNCrypt": ["VNC auth, Server-authenticated TLS"]}
    aten = vnc("Tight")
    aten["scripts"]["vnc-info"]["data"]["Tight auth"] = "ATEN KVM VNC"
    for said in (vnc("VNC Authentication"), vnc("VNC Authentication", "VeNCrypt", **asks), aten):
        _, outcomes = seen(5901, said)
        assert (outcomes["vnc_without_password"], outcomes["exposed_vnc"]) == (CLEAR, Found("high", what))
    # A list that the script didn't get could have one without a password.
    for said in (vnc("VeNCrypt"), vnc("VNC Authentication", "TLS"), vnc("Tight", "VeNCrypt", **asks)):
        assert seen(5901, said)[1]["vnc_without_password"] == UNKNOWN
    # Its script failed, or found nothing to say.
    failed = refusing(port("vnc"), "vnc-info", "Too many authentication failures")
    for said in (port("vnc"), failed, answering(port("vnc"), "vnc-info")):
        assert seen(5901, said)[1]["vnc_without_password"] == UNKNOWN
    assert seen(5900, guessed("vnc"))[1]["vnc_without_password"] == CLEAR
    assert seen(5900, port("ssh"))[1]["vnc_without_password"] == CLEAR


def test_docker_answers_nobody_or_anyone():
    _, outcomes = seen(2375, DOCKER)
    assert outcomes["exposed_docker_api"] == Found("critical", {"port": 2375, "product": "Docker remote API", "version": "29.10.2"})
    # With client certificates, Nmap only has the port's number.
    _, outcomes = seen(2376, DOCKER_ASKS)
    assert outcomes["exposed_docker_api"] == Found("medium", {"port": 2376, "identified": False})


# --- which OpenSearch it is -----------------------------------------------------------------------------


def test_opensearch_is_told_by_its_answer():
    def told(said, row=None):
        row, _ = seen(9200, said, row=row)
        return row.name, row.product, row.version, row.extra_info, row.method, row.tunnel

    greeting = "name: node-1; cluster: search; Lucene"
    assert told(OPENSEARCH) == ("http", "OpenSearch", "2.19.1", f"{greeting} 9.12.1", "probed", None)
    assert told(OPENSEARCH_3) == ("http", "OpenSearch", "3.10.1", f"{greeting} 10.6.0", "probed", None)
    over_tls = {**OPENSEARCH_3_ASKS, "service": {**OPENSEARCH_3_ASKS["service"], "tunnel": "ssl"}}
    assert told(over_tls) == ("http", "OpenSearch", "3.10.1", "Basic auth", "probed", "ssl")
    assert told(OPENSEARCH_3_STARTS) == ("http", "OpenSearch", "3.10.1", None, "probed", None)
    # Signing in some other way than with a password, or without saying how.
    asks = 'WWW-Authenticate: X-Security-IdP realm="OpenSearch Security" location="https://sso.example.com"'
    assert told(web(_UNKNOWN, "401 Unauthorized", asks, "Unauthorized"))[1:4] == ("OpenSearch", None, "X-Security-IdP auth")
    assert told(web(_UNKNOWN, "401 Unauthorized", HEADER))[1:4] == ("OpenSearch", "3.10.1", "HTTP auth")
    # Nmap lists the requests that got the same answer together.
    page = OPENSEARCH["scripts"][opensearch.ANSWERS]["data"]["GetRequest"]
    assert told(answering(_UNKNOWN, opensearch.ANSWERS, "", {"FourOhFourRequest, GetRequest": page})) == told(OPENSEARCH)
    # What Nmap recognised stays as it said it.
    assert told(OPENSEARCH_ASKS)[1] == "Amazon OpenSearch REST API"
    assert told({**OPENSEARCH, "service": port("http", product="nginx")["service"]})[1] == "nginx"


@pytest.mark.parametrize(
    "said",
    [
        _UNKNOWN,
        web(_UNKNOWN, "200 OK", JSON, '"name" : "node-1",', '"tagline" : "You Know, for Search"'),
        # Its words on somebody's page, or in the answer to something else.
        web(_UNKNOWN, "200 OK", "content-type: text/html", "<p>The OpenSearch Project: https://opensearch.org/</p>"),
        web(_UNKNOWN, "200 OK", "content-type: text/html", f"<p>{HEADER}</p>"),
        answering(_UNKNOWN, opensearch.ANSWERS, "", {"HTTPOptions": f"\n    HTTP/1.0 200 OK\n    {HEADER}"}),
        answering(_UNKNOWN, opensearch.ANSWERS, "", {"GetRequest": f"\n    {HEADER}"}),
        *(
            answering(_UNKNOWN, opensearch.ANSWERS, "x", odd)
            for odd in ("text", 7, ["GetRequest"], {"GetRequest": None}, {"GetRequest": [1]})
        ),
    ],
)
def test_what_isn_t_opensearch(said):
    row, outcomes = seen(9200, said)
    assert (row.name, row.product, row.method) == ("wap-wsp", None, "table")
    assert outcomes["exposed_database"] == Found("medium", {"port": 9200, "database": "Elasticsearch", "identified": False})
    assert outcomes["database_without_password"] == CLEAR


def test_a_greeting_that_isn_t_whole_proves_nothing():
    row, outcomes = seen(9200, web(_UNKNOWN, "200 OK", HEADER, JSON, *GREETING[:2]))
    assert (row.product, row.version, row.extra_info) == ("OpenSearch", "3.10.1", None)
    assert outcomes["database_without_password"] == UNKNOWN


def test_kibana_is_no_database():
    _, outcomes = seen(5601, port("http", product="Elasticsearch Kibana", version="9.2.3", extrainfo="serverName: kibana"))
    assert not [rule for rule, outcome in outcomes.items() if isinstance(outcome, Found)]


def test_an_answer_of_an_earlier_night_proves_nothing_tonight():
    cut_off = answering(guessed("mongod"), STATUS, _CUT_OFF)
    for number, said, tonight in ((9200, OPENSEARCH, _UNKNOWN), (27017, mongodb("4.4.30", _ANSWERED), cut_off)):
        row, outcomes = seen(number, said)
        assert isinstance(outcomes["database_without_password"], Found)
        # Nmap can't tell what answers there, so the port keeps what is known of it.
        kept, outcomes = seen(number, tonight, row=row)
        assert (kept.method, kept.product) == ("probed", row.product) and kept.product
        assert outcomes["database_without_password"] == UNKNOWN


# --- night by night -------------------------------------------------------------------------------------


async def open_now(sky, number=6379):
    """The exposures of ``HOST``'s port that are open, with their severities."""
    return {rule: found.severity for (rule, where), found in (await sky.findings()).items() if where == f"{HOST}:{number}"}


def exposed(event):
    return [(entry["rule"], entry["severity"], entry["port"]) for entry in block(event)["exposures"]]


def test_a_password_that_goes_is_news_and_one_that_is_set_ends_it(monkeypatch):
    async def scenario(sky):
        listening = sky.net.hosts[HOST].tcp
        listening[6379] = REDIS_ASKS
        await moved_in(sky)
        assert await open_now(sky) == {"exposed_database": "high"} and await sky.told() == []

        listening[6379] = REDIS
        await sky.night()
        [event] = await sky.told()
        assert (event.trigger.value, event.severity.value, exposed(event)) == (
            EXPOSURES,
            "Critical",
            [("database_without_password", "Critical", 6379)],
        )
        assert event.subject == f"Attack surface: A database lets anyone in without a password on {HOST} (ACME)"
        both = {"exposed_database": "high", "database_without_password": "critical"}
        assert await open_now(sky) == both

        # A night that can't tell changes nothing, and neither does the next one like the first.
        for said in (refusing(_REDIS, INFO, NO_ANSWER), REDIS_IS_FULL, guessed("redis"), REDIS):
            listening[6379] = said
            await sky.night()
            assert await open_now(sky) == both and len(await sky.told()) == 1

        since = await sky.last_event()
        listening[6379] = REDIS_ASKS
        await sky.night()
        assert await open_now(sky) == {"exposed_database": "high"}
        about = {"rule": "database_without_password", "severity": "critical"}
        assert ("finding_resolved", HOST, 6379, about) in await sky.events(since=since)
        assert len(await sky.told()) == 1

    run_scans(scenario, monkeypatch, company())


def test_what_was_open_before_the_rule_was_there_is_told_once(monkeypatch):
    async def scenario(sky):
        listening = sky.net.hosts[HOST].tcp
        listening.update({6379: REDIS, 2375: DOCKER, 9200: OPENSEARCH})
        with monkeypatch.context() as earlier:
            earlier.delitem(exposure.RULES, "database_without_password")
            await moved_in(sky)
        assert await sky.told() == []
        # What is stored of the other one says so too, but it is from an earlier night.
        listening[9200] = _UNKNOWN
        await sky.night()
        [event] = await sky.told()
        assert exposed(event) == [("database_without_password", "Critical", 6379)]
        listening[9200] = OPENSEARCH
        await sky.night()
        _, event = await sky.told()
        assert exposed(event) == [("database_without_password", "Critical", 9200)]
        await sky.night()
        assert len(await sky.told()) == 2

    run_scans(scenario, monkeypatch, company())


def test_docker_that_was_fixed_while_its_port_was_closed_isn_t_critical_again(monkeypatch):
    async def scenario(sky):
        listening = sky.net.hosts[HOST].tcp
        listening[2376] = DOCKER
        await moved_in(sky)
        assert await open_now(sky, 2376) == {"exposed_docker_api": "critical"}
        del listening[2376]
        for _ in range(3):
            await sky.night()
        assert await open_now(sky, 2376) == {}
        # The port keeps what was known of it, but that isn't what answers now.
        listening[2376] = DOCKER_ASKS
        await sky.night()
        assert await open_now(sky, 2376) == {"exposed_docker_api": "medium"}
        assert [exposed(event) for event in await sky.told() if event.trigger.value == EXPOSURES] == [
            [("exposed_docker_api", "Medium", 2376)],
        ]

    run_scans(scenario, monkeypatch, company())


def test_a_new_port_that_lets_anyone_in_leads_the_news(monkeypatch):
    async def scenario(sky):
        await moved_in(sky)
        sky.net.host(NEW, {5900: vnc("None", open_to_all=True), 9200: OPENSEARCH})
        await sky.night()
        services, exposures = await sky.told()
        assert (services.trigger.value, [entry["name"] for entry in block(services)["services"]]) == (SERVICES, ["vnc", "http"])
        assert exposures.severity.value == "Critical" and block(exposures)["severities"] == {"Critical": 2, "High": 2}
        assert exposed(exposures)[:2] == [("database_without_password", "Critical", 9200), ("vnc_without_password", "Critical", 5900)]

    run_scans(scenario, monkeypatch, company())


def test_a_search_engine_that_nmap_didn_t_know_isn_t_another_one_now(monkeypatch):
    async def scenario(sky):
        listening = sky.net.hosts[HOST].tcp
        listening[9200] = _UNKNOWN
        await moved_in(sky)
        assert await open_now(sky, 9200) == {"exposed_database": "medium"}
        listening[9200] = OPENSEARCH
        await sky.night()
        # What only the port's number said before isn't a change.
        assert await sky.events("service_changed") == []
        assert await open_now(sky, 9200) == {"exposed_database": "high", "database_without_password": "critical"}

    run_scans(scenario, monkeypatch, company())


def test_a_database_that_stops_talking_is_believed_after_a_week(monkeypatch):
    async def scenario(sky):
        listening = sky.net.hosts[HOST].tcp
        listening[11211] = MEMCACHED
        await moved_in(sky)
        listening[11211] = MEMCACHED_SASL
        nights = []
        for _ in range(8):
            await sky.night()
            nights.append(await open_now(sky, 11211))
        assert nights[:6] == [{"exposed_database": "high", "database_without_password": "critical"}] * 6
        # Only the port's number speaks for it now.
        assert nights[-1] == {"exposed_database": "medium"}

    run_scans(scenario, monkeypatch, company())


def test_one_that_says_it_asks_for_a_password_is_believed_at_once(monkeypatch):
    async def scenario(sky):
        listening = sky.net.hosts[HOST].tcp
        listening[11211] = MEMCACHED
        await moved_in(sky)
        # Nmap doesn't know it any more, so the port keeps what is known of it.
        listening[11211] = MEMCACHED_ASKS
        await sky.night()
        assert await open_now(sky, 11211) == {"exposed_database": "high"}

    run_scans(scenario, monkeypatch, company())


def test_memcached_over_udp_is_found_by_the_scan_for_it(monkeypatch):
    async def scenario(sky):
        sky.net.hosts[HOST].udp[11211] = answering(guessed("memcache"), STATS, "", SETTINGS)
        await sky.customer("192.0.2.0/28", udp_enabled=True)
        await sky.night()
        await sky.weekend()
        assert await open_now(sky, 11211) == {"exposed_database": "high", "database_without_password": "critical"}

    run_scans(scenario, monkeypatch, company())
