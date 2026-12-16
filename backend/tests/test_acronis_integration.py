"""Acronis Cyber Protect Cloud: the call to the copilot-acronis-module container and its job.

Pinned here: credentials masked everywhere but on the wire, the `BASE_URL` auth key refused unless
it is an https host (the client secret is sent there), a missing or failing module raising with
something an operator can act on, a collection answering fixed texts (never an exception's own),
one collection per customer at a time, the window the job asks for, the job raising when any
customer failed or may have missed events (`last_success` is stamped only when the job returns),
and the job being an admin's.

No DB, no network. Run with: cd backend && python -m pytest tests/test_acronis_integration.py
"""
import asyncio
import contextlib
import inspect
import json
import os
import types
from datetime import datetime
from datetime import timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

from app.integrations.acronis.services.collection_cursor import Cursor  # noqa: E402
from app.integrations.modules.routes import acronis as acronis_routes  # noqa: E402
from app.integrations.modules.schema.acronis import AcronisAuthKeys  # noqa: E402
from app.integrations.modules.schema.acronis import CollectAcronis  # noqa: E402
from app.integrations.modules.schema.acronis import InvokeAcronisRequest  # noqa: E402
from app.integrations.modules.schema.acronis import InvokeAcronisResponse  # noqa: E402
from app.integrations.modules.services import acronis as acronis_service  # noqa: E402
from app.schedulers.services import invoke_acronis as invoke_acronis_module  # noqa: E402

SECRETS = ("wazuh-pw-9f3a", "acronis-secret-4c88")
NOW = datetime(2026, 12, 11, 10, 0, 0)


@pytest.fixture(autouse=True)
def _no_collection_running(monkeypatch):
    # One lock per customer per process; each test runs its own event loop.
    monkeypatch.setattr(acronis_service, "_collections", {}, raising=False)
    monkeypatch.setattr(acronis_service, "_busy_until", {}, raising=False)


def _payload(time_range="-15m"):
    return CollectAcronis(
        integration="acronis",
        customer_code="acme",
        graylog_host="192.0.2.20",
        graylog_port="12201",
        wazuh_indexer_host="https://192.0.2.30:9200",
        wazuh_indexer_username="admin",
        wazuh_indexer_password=SECRETS[0],
        base_url="https://us5-cloud.acronis.com",
        client_id="client-1",
        client_secret=SECRETS[1],
        time_range=time_range,
    )


# --- payload ---------------------------------------------------------------------------------


def test_rendering_the_payload_does_not_expose_credentials():
    rendered = f"{_payload()}"

    for secret in SECRETS:
        assert secret not in rendered
    assert "acme" in rendered


def test_to_wire_carries_the_real_credentials_and_the_window():
    wire = _payload().to_wire()

    assert wire["wazuh_indexer_password"] == SECRETS[0]
    assert wire["client_secret"] == SECRETS[1]
    assert wire["time_range"] == "-15m"
    assert SECRETS[1] in json.dumps(wire)


@pytest.mark.parametrize(
    "value, expected",
    [
        ("https://us5-cloud.acronis.com", "https://us5-cloud.acronis.com"),
        ("  https://US5-Cloud.Acronis.com/  ", "https://us5-cloud.acronis.com"),
    ],
)
def test_the_base_url_auth_key_is_kept_as_an_https_host(value, expected):
    keys = AcronisAuthKeys(BASE_URL=value, CLIENT_ID="client-1", CLIENT_SECRET=SECRETS[1])

    assert keys.BASE_URL == expected


@pytest.mark.parametrize(
    "value",
    [
        "http://us5-cloud.acronis.com",
        "us5-cloud.acronis.com",
        "https://user:pw@us5-cloud.acronis.com",
        "https://us5-cloud.acronis.com:8443",
        "https://us5-cloud.acronis.com/api/2",
        "https://us5-cloud.acronis.com?x=1",
        "https://us5-cloud.acronis.com#x",
    ],
)
def test_a_base_url_auth_key_that_is_not_an_https_host_is_refused_without_repeating_it(value):
    with pytest.raises(ValidationError) as excinfo:
        AcronisAuthKeys(BASE_URL=value, CLIENT_ID="client-1", CLIENT_SECRET=SECRETS[1])

    (error,) = excinfo.value.errors(include_input=False)
    assert error["loc"] == ("BASE_URL",)
    assert value.strip() not in error["msg"]


def test_the_auth_keys_never_show_the_client_secret():
    keys = AcronisAuthKeys(BASE_URL="https://us5-cloud.acronis.com", CLIENT_ID="client-1", CLIENT_SECRET=SECRETS[1])

    assert SECRETS[1] not in repr(keys)


# --- module transport ------------------------------------------------------------------------


def _fake_httpx(handler, clients=None):
    """httpx with the module's transport replaced by `handler` (which may be async); `clients`
    collects the keyword arguments each client was made with."""

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            if clients is not None:
                clients.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc_info):
            return False

        async def post(self, url, **kwargs):
            answer = handler(url, **kwargs)
            return await answer if inspect.isawaitable(answer) else answer

    return types.SimpleNamespace(
        AsyncClient=_FakeAsyncClient,
        ConnectError=httpx.ConnectError,
        ConnectTimeout=httpx.ConnectTimeout,
        ReadTimeout=httpx.ReadTimeout,
        TimeoutException=httpx.TimeoutException,
        HTTPError=httpx.HTTPError,
    )


def _counts_answer(url, **kwargs):
    body = {"success": True, "message": "ok", "incidents": 2, "detections": 0, "alerts": 1}
    return httpx.Response(200, request=httpx.Request("POST", url), json=body)


def test_a_run_posts_the_unmasked_body_to_the_module(monkeypatch):
    sent = {}

    def handler(url, **kwargs):
        sent.update(url=url, body=kwargs["json"])
        return _counts_answer(url)

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))
    asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert sent["url"] == "http://copilot-acronis-module/collect"
    assert sent["body"]["client_secret"] == SECRETS[1]


def test_an_unreachable_module_says_which_container_to_run(monkeypatch):
    def handler(url, **kwargs):
        raise httpx.ConnectError("[Errno -2] Name or service not known")

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    message = str(excinfo.value)
    assert isinstance(excinfo.value, acronis_service.AcronisModuleError)
    assert "ghcr.io/socfortress/copilot-acronis-module" in message
    assert "copilot-acronis-module" in message
    assert "Errno" not in message  # the network error's own text stays in the log


def test_a_module_that_does_not_answer_in_time_counts_as_still_collecting_for_a_while(monkeypatch):
    # CoPilot stops waiting, the module doesn't: a second collection started now would ship what the
    # first is shipping.
    clock = {"now": 1000.0}
    monkeypatch.setattr(acronis_service, "_monotonic", lambda: clock["now"], raising=False)

    def handler(url, **kwargs):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with pytest.raises(acronis_service.AcronisModuleError) as excinfo:
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert str(excinfo.value) == (
        "The Acronis module did not answer within 120 seconds. It may still be collecting, so this customer is not "
        "collected again for 15 minutes."
    )
    assert acronis_service.collection_running("ACME")  # whatever the case
    clock["now"] += 15 * 60 - 1
    assert acronis_service.collection_running("acme")
    clock["now"] += 2
    assert not acronis_service.collection_running("acme")


@pytest.mark.parametrize("status", [200, 502])
def test_a_customer_the_module_just_answered_for_is_left_alone_while_its_events_reach_the_index(monkeypatch, status):
    # What the module shipped takes a moment to be searchable: a collection started right after
    # would not find it in the index, and ship it again.
    clock = {"now": 1000.0}
    monkeypatch.setattr(acronis_service, "_monotonic", lambda: clock["now"], raising=False)

    def handler(url, **kwargs):
        return httpx.Response(status, request=httpx.Request("POST", url), json={"incidents": 0, "detections": 0, "alerts": 0})

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with contextlib.suppress(acronis_service.AcronisModuleError):
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert acronis_service.collection_running("ACME")
    clock["now"] += 29
    assert acronis_service.collection_running("acme")
    clock["now"] += 2
    assert not acronis_service.collection_running("acme")


def test_the_module_is_called_directly_never_through_a_proxy(monkeypatch):
    # The body carries the customer's Acronis secret and the indexer's password, in plain HTTP on the
    # Docker network; a host proxy setting must not send it anywhere else.
    clients = []
    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(_counts_answer, clients))

    asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert clients and all(client.get("trust_env") is False for client in clients)


def test_a_module_that_cannot_be_reached_in_time_is_not_collecting(monkeypatch):
    def handler(url, **kwargs):
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with pytest.raises(acronis_service.AcronisModuleError) as excinfo:
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert str(excinfo.value).startswith("Could not reach the Acronis module at http://copilot-acronis-module/collect.")
    assert not acronis_service.collection_running("acme")


@pytest.mark.parametrize(
    "body",
    [
        b"null",
        b"[]",
        b'"done"',
        b"not json",
        b"{}",  # the module always sends all three counts
        b'{"incidents": 1, "detections": 0}',
        b'{"incidents": "lots", "detections": 0, "alerts": 0}',
        b'{"incidents": -1, "detections": 0, "alerts": 0}',
        b'{"incidents": 0, "detections": 0, "alerts": true}',
        b'{"incidents": 0, "detections": 0, "alerts": null}',
    ],
)
def test_an_answer_from_the_module_that_cannot_be_read_is_a_failure(monkeypatch, body):
    def handler(url, **kwargs):
        return httpx.Response(200, request=httpx.Request("POST", url), content=body)

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with pytest.raises(acronis_service.AcronisModuleError) as excinfo:
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert str(excinfo.value) == "The Acronis module's answer could not be read."


def test_the_modules_counts_are_kept(monkeypatch):
    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(_counts_answer))

    assert asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload())) == {"incidents": 2, "detections": 0, "alerts": 1}


def test_a_connection_to_the_module_that_breaks_says_so_without_its_text(monkeypatch):
    def handler(url, **kwargs):
        raise httpx.RemoteProtocolError("Server disconnected without sending a response.")

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with pytest.raises(acronis_service.AcronisModuleError) as excinfo:
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    # The request may have reached it: the module goes on with a collection whose caller has gone.
    assert str(excinfo.value) == (
        "The connection to the Acronis module failed before it answered. It may still be collecting, so this "
        "customer is not collected again for 15 minutes."
    )
    assert acronis_service.collection_running("acme")


def test_a_module_failure_names_what_failed(monkeypatch):
    def handler(url, **kwargs):
        detail = "Alerts: Acronis answered HTTP 403 on /api/alert_manager/v1/alerts"
        return httpx.Response(502, request=httpx.Request("POST", url), json={"detail": detail})

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert str(excinfo.value) == "The Acronis module answered HTTP 502: Alerts: Acronis answered HTTP 403 on /api/alert_manager/v1/alerts"


def test_a_module_failure_without_a_readable_detail_still_raises(monkeypatch):
    def handler(url, **kwargs):
        return httpx.Response(500, request=httpx.Request("POST", url), text="<html>Internal Server Error</html>")

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert str(excinfo.value) == "The Acronis module answered HTTP 500"


# --- the window ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "read_until, expected",
    [
        (None, "-1440m"),  # nothing collected yet: the last day
        (NOW - timedelta(minutes=10), "-15m"),  # since the last collection began, 5 minutes overlap
        (NOW - timedelta(minutes=10, seconds=1), "-16m"),  # whole minutes, rounded up
        (NOW - timedelta(days=3), "-1440m"),  # at most a day
        (NOW + timedelta(minutes=2), "-5m"),  # a clock ahead still reads the overlap
    ],
)
def test_a_customer_reads_from_where_its_last_collection_began(read_until, expected):
    assert invoke_acronis_module.collection_time_range(read_until, now=NOW) == expected


# --- scheduled job ---------------------------------------------------------------------------


class _Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


def _install_fake_db(monkeypatch, customer_codes, cursors=None, deployed=None):
    """The deployed customers, and an in-memory cursor store in place of `acronis_collection_cursor`:
    `cursors` holds each customer's `read_until`, `deployed` its `deployed_at`.

    Returns what the job did to them: `statements` run, `cursors` and `rollbacks`.
    """
    statements, rollbacks = [], []
    cursors = {} if cursors is None else cursors
    deployed = {} if deployed is None else deployed

    class _Result:
        def scalars(self):
            return [types.SimpleNamespace(customer_code=code) for code in customer_codes]

    class _Session:
        async def execute(self, stmt):
            statements.append(stmt)
            return _Result()

        async def rollback(self):
            rollbacks.append(True)

    @contextlib.asynccontextmanager
    async def _get_db_session():
        yield _Session()

    async def _read_cursor(session, customer_code):
        return Cursor(cursors.get(customer_code), deployed.get(customer_code))

    async def _record(session, customer_code, when):
        cursors[customer_code] = when

    monkeypatch.setattr(invoke_acronis_module, "get_db_session", _get_db_session)
    monkeypatch.setattr(invoke_acronis_module, "read_cursor", _read_cursor)
    monkeypatch.setattr(invoke_acronis_module, "record_read_until", _record)
    return types.SimpleNamespace(statements=statements, cursors=cursors, rollbacks=rollbacks)


def test_the_job_collects_only_deployed_acronis_customers_in_a_fixed_order(monkeypatch):
    statements = _install_fake_db(monkeypatch, ["acme"]).statements

    async def _collect(_request, _session):
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    (stmt,) = statements
    compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "integration_service_name = 'Acronis'" in compiled
    assert "deployed" in compiled
    assert "ORDER BY customer_integrations.customer_code" in compiled


def test_each_customer_reads_from_its_own_cursor_and_a_new_one_reads_the_last_day(monkeypatch):
    _install_fake_db(monkeypatch, ["acme", "contoso"], cursors={"acme": NOW - timedelta(minutes=10)})
    monkeypatch.setattr(invoke_acronis_module, "utcnow", _Clock())
    asked = []

    async def _collect(request, _session):
        asked.append((request.customer_code, request.time_range))
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    result = asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert asked == [("acme", "-15m"), ("contoso", "-1440m")]  # contoso: deployed after the job's first run
    assert result.success is True
    assert "2 customer(s)" in result.message


def test_a_collection_that_succeeds_moves_the_cursor_to_when_it_began(monkeypatch):
    # The module reads up to its own clock, at some point after the call began: what was updated
    # before the call began has been read, what came during the call may not have been.
    cursors = _install_fake_db(monkeypatch, ["acme"]).cursors
    clock = _Clock()
    monkeypatch.setattr(invoke_acronis_module, "utcnow", clock)

    async def _collect(request, _session):
        clock.now += timedelta(minutes=2)
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert cursors == {"acme": NOW}


@pytest.mark.parametrize("outcome", ["raises", "fails"])
def test_a_collection_that_fails_leaves_the_cursor_where_it_was(monkeypatch, outcome):
    # A first collection that ships part of the day and then fails must read the whole day again.
    earlier = NOW - timedelta(hours=1)
    cursors = _install_fake_db(monkeypatch, ["acme", "contoso"], cursors={"acme": earlier}).cursors
    monkeypatch.setattr(invoke_acronis_module, "utcnow", _Clock())

    async def _collect(request, _session):
        if outcome == "raises":
            raise RuntimeError("The Acronis module answered HTTP 502: Could not read Acronis incidents")
        return InvokeAcronisResponse(success=False, message="Acronis refused the API client credentials (HTTP 401)")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    with pytest.raises(RuntimeError):
        asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert cursors == {"acme": earlier}


def test_a_cursor_that_cannot_be_recorded_fails_the_run_and_the_next_reads_from_the_old_one(monkeypatch):
    earlier = NOW - timedelta(hours=1)
    cursors = _install_fake_db(monkeypatch, ["acme"], cursors={"acme": earlier}).cursors
    monkeypatch.setattr(invoke_acronis_module, "utcnow", _Clock())

    async def _record(session, customer_code, when):
        raise ConnectionError("MySQL went away")

    async def _collect(request, _session):
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "record_read_until", _record)
    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert "acme" in str(excinfo.value)
    assert cursors == {"acme": earlier}


def test_a_cursor_that_cannot_be_read_fails_that_customer_only(monkeypatch):
    db = _install_fake_db(monkeypatch, ["acme", "broken", "contoso"])
    cursors = db.cursors
    monkeypatch.setattr(invoke_acronis_module, "utcnow", _Clock())

    async def _read_cursor(session, customer_code):
        if customer_code == "broken":
            raise ConnectionError("Lost connection to MySQL server during query")
        return Cursor()

    collected = []

    async def _collect(request, _session):
        collected.append(request.customer_code)
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "read_cursor", _read_cursor)
    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert collected == ["acme", "contoso"]
    assert "1 of 3" in str(excinfo.value)
    assert "broken: the collection could not run (ConnectionError)" in str(excinfo.value)
    assert "Lost connection" not in str(excinfo.value)
    assert set(cursors) == {"acme", "contoso"}
    assert db.rollbacks  # the session is usable again for the next customer


@pytest.mark.parametrize("outcome", ["raises", "fails"])
def test_a_failed_collection_rolls_the_shared_session_back_before_the_next_customer(monkeypatch, outcome):
    # collect_acronis_for_customer reads the database and answers success=False on any error,
    # which can leave the session waiting for a rollback.
    db = _install_fake_db(monkeypatch, ["acme", "contoso"])
    events = []

    async def _read_cursor(session, customer_code):
        events.append(("read", customer_code, len(db.rollbacks)))
        return Cursor()

    async def _collect(request, _session):
        if request.customer_code == "acme":
            if outcome == "raises":
                raise RuntimeError("module unreachable")
            return InvokeAcronisResponse(success=False, message="(pymysql.err.OperationalError) lock wait timeout")
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "read_cursor", _read_cursor)
    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    with pytest.raises(RuntimeError):
        asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert events == [("read", "acme", 0), ("read", "contoso", 1)]


def test_one_customers_failure_does_not_skip_the_others_and_fails_the_run(monkeypatch):
    _install_fake_db(monkeypatch, ["broken", "failing", "healthy"])
    attempted = []

    async def _collect(request, _session):
        attempted.append(request.customer_code)
        if request.customer_code == "broken":
            raise RuntimeError("module unreachable")
        if request.customer_code == "failing":
            return InvokeAcronisResponse(success=False, message="Acronis refused the API client credentials (HTTP 401)")
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert attempted == ["broken", "failing", "healthy"]
    message = str(excinfo.value)
    assert "failed for 2 of 3" in message
    assert "broken: the collection could not run (RuntimeError); the reason is in the log" in message
    assert "module unreachable" not in message
    assert "failing: Acronis refused the API client credentials (HTTP 401)" in message


@pytest.mark.parametrize("seed", range(40))
def test_no_customer_is_left_a_gap_whatever_the_runs_look_like(monkeypatch, seed):
    """Several runs of the real job: calls of any length, customers in any number, added and
    removed between runs, failures. Every successful read must start where the customer's previous
    successful read could have stopped, or earlier.

    The module turns the window into `since = its clock - window` when the request arrives
    (`since_ns=now_ns() - request.window_ns` in its route), then reads Acronis until some moment of
    the call. So a read covers [since, that moment], and the next read's `since` must be no later.
    """
    import random

    rng = random.Random(seed)
    clock = _Clock()
    monkeypatch.setattr(invoke_acronis_module, "utcnow", clock)
    every = [f"c{n}" for n in range(12)]
    deployed = rng.sample(every, rng.randint(1, 12))
    cursors = _install_fake_db(monkeypatch, deployed).cursors
    covered_until = {}  # customer -> the moment its last successful read reached
    gaps, checked = [], []

    async def _collect(request, _session):
        arrived = clock.now + timedelta(seconds=rng.uniform(0, 2))  # the request reaching the module
        took = timedelta(seconds=rng.uniform(2, 600))
        read_to = arrived + timedelta(seconds=rng.uniform(0, took.total_seconds() - 2))
        clock.now += took
        if rng.random() < 0.2:
            return InvokeAcronisResponse(success=False, message="Could not read Acronis incidents")
        since = arrived - timedelta(minutes=int(request.time_range[1:-1]))
        previous = covered_until.get(request.customer_code)
        if previous is not None and request.time_range != "-1440m" and since > previous:
            gaps.append((request.customer_code, previous, since))  # the job swallows an exception from here
        checked.append(previous is not None)
        covered_until[request.customer_code] = read_to
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    for _ in range(8):
        rng.shuffle(deployed)
        if rng.random() < 0.3 and len(deployed) > 1:
            deployed.pop()  # un-deployed between runs
        if rng.random() < 0.3:
            deployed.append(rng.choice(every))
        deployed[:] = list(dict.fromkeys(deployed))
        _install_fake_db(monkeypatch, sorted(deployed), cursors=cursors)
        with contextlib.suppress(RuntimeError):
            asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())
        clock.now += timedelta(minutes=rng.choice([1, 5, 30, 120]))

    assert gaps == []
    assert any(checked)  # some customer was read twice, so the comparison ran


# --- the cursor, on a real database ----------------------------------------------------------


def _cursor_db():
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import StaticPool
    from sqlmodel import SQLModel

    from app.integrations.acronis.models.collection import AcronisCollectionCursor

    engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    async def create():
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=[AcronisCollectionCursor.__table__]))

    asyncio.run(create())
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def test_the_cursor_is_kept_per_customer_and_moved_forward():
    from app.integrations.acronis.services import collection_cursor as cursor

    sessions = _cursor_db()

    async def scenario():
        async with sessions() as session:
            assert await cursor.read_cursor(session, "ACME") == Cursor(None, None)
            await cursor.record_read_until(session, "ACME", NOW)
            await cursor.record_read_until(session, "CONTOSO", NOW - timedelta(hours=2))
            await cursor.record_read_until(session, "ACME", NOW + timedelta(minutes=5))
        async with sessions() as session:  # committed
            return await cursor.read_cursor(session, "ACME"), await cursor.read_cursor(session, "CONTOSO")

    assert asyncio.run(scenario()) == (Cursor(NOW + timedelta(minutes=5), None), Cursor(NOW - timedelta(hours=2), None))


def test_the_cursor_is_stored_in_whole_seconds_never_after_the_collection_began():
    # MySQL's DATETIME keeps whole seconds and rounds: 10:00:00.6 would be stored as 10:00:01,
    # after the module had computed its `since`.
    from app.integrations.acronis.services import collection_cursor as cursor

    sessions = _cursor_db()
    began = NOW + timedelta(microseconds=600_000)

    async def scenario():
        async with sessions() as session:
            await cursor.record_read_until(session, "ACME", began)
        async with sessions() as session:
            return await cursor.read_cursor(session, "ACME")

    assert asyncio.run(scenario()).read_until == NOW


def test_a_deploy_starts_the_customer_over_and_waits_for_the_callers_commit():
    from app.integrations.acronis.services import collection_cursor as cursor

    sessions = _cursor_db()
    deployed = NOW + timedelta(hours=1, microseconds=600_000)

    async def scenario():
        async with sessions() as session:
            await cursor.record_read_until(session, "ACME", NOW)
            await cursor.record_read_until(session, "CONTOSO", NOW)
        async with sessions() as session:
            await cursor.start_over(session, "ACME", deployed_at=deployed)
            await session.rollback()  # a Deploy that failed keeps the cursor
        async with sessions() as session:
            assert await cursor.read_cursor(session, "ACME") == Cursor(NOW, None)
            await cursor.start_over(session, "ACME", deployed_at=deployed)
            await session.commit()
        async with sessions() as session:
            after_deploy = await cursor.read_cursor(session, "ACME"), await cursor.read_cursor(session, "CONTOSO")
            await cursor.record_read_until(session, "ACME", NOW + timedelta(hours=2))
        async with sessions() as session:
            return after_deploy, await cursor.read_cursor(session, "ACME")

    after_deploy, after_collection = asyncio.run(scenario())
    assert after_deploy == (Cursor(None, NOW + timedelta(hours=1)), Cursor(NOW, None))
    assert after_collection == Cursor(NOW + timedelta(hours=2), NOW + timedelta(hours=1))  # the Deploy is kept


def test_the_job_on_a_real_session_recovers_from_a_failed_customer_and_records_the_others(monkeypatch):
    """The job's shared AsyncSession, the cursor table and the integrations table on SQLite: a
    collection that leaves the session failed is rolled back, and the next customer is read and
    recorded."""
    from sqlmodel import SQLModel

    from app.integrations.acronis.models.collection import AcronisCollectionCursor
    from app.integrations.acronis.services import collection_cursor as cursor
    from app.integrations.models.customer_integration_settings import (
        CustomerIntegrations,
    )

    sessions = _cursor_db()

    async def setup():
        async with sessions() as session:
            conn = await session.connection()
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=[CustomerIntegrations.__table__]))
            for code in ("ACME", "BROKEN", "CONTOSO"):
                session.add(
                    CustomerIntegrations(
                        customer_code=code,
                        customer_name=code,
                        integration_service_id=1,
                        integration_service_name="Acronis",
                        deployed=True,
                    ),
                )
            session.add(AcronisCollectionCursor(customer_code="CONTOSO", read_until=NOW - timedelta(minutes=10)))
            await session.commit()

    asyncio.run(setup())

    @contextlib.asynccontextmanager
    async def _get_db_session():
        async with sessions() as session:
            yield session

    async def _collect(request, session):
        if request.customer_code == "BROKEN":
            session.add(AcronisCollectionCursor(customer_code="CONTOSO", read_until=NOW))  # its key is taken
            try:
                await session.flush()
            except Exception:  # noqa: BLE001
                pass  # as collect_acronis_for_customer does: the session is left needing a rollback
            return InvokeAcronisResponse(
                success=False,
                message="The Acronis collection failed unexpectedly; the reason is in CoPilot's log.",
            )
        return InvokeAcronisResponse(success=True, message="ok", incidents=0)

    asked = {}

    async def _recording_collect(request, session):
        asked[request.customer_code] = request.time_range
        return await _collect(request, session)

    monkeypatch.setattr(invoke_acronis_module, "get_db_session", _get_db_session)
    monkeypatch.setattr(invoke_acronis_module, "utcnow", _Clock())
    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _recording_collect)

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    async def cursors():
        async with sessions() as session:
            return {code: await cursor.read_cursor(session, code) for code in ("ACME", "BROKEN", "CONTOSO")}

    assert asked == {"ACME": "-1440m", "BROKEN": "-1440m", "CONTOSO": "-15m"}
    assert "failed for 1 of 3 customer(s): BROKEN" in str(excinfo.value)
    assert asyncio.run(cursors()) == {"ACME": Cursor(NOW, None), "BROKEN": Cursor(None, None), "CONTOSO": Cursor(NOW, None)}


# --- the analyst route's window ----------------------------------------------------------------


@pytest.mark.parametrize("value", ["-1440m", "-24h", "-1m", "-15m"])
def test_a_window_of_up_to_a_day_is_accepted(value):
    from app.integrations.modules.schema.acronis import InvokeAcronisRequest

    assert InvokeAcronisRequest(customer_code="ACME", time_range=value).time_range == value


@pytest.mark.parametrize("value", ["-1441m", "-25h", "-9999h", "-0m", "-0h"])
def test_a_window_longer_than_a_day_or_empty_is_refused(value):
    from app.integrations.modules.schema.acronis import InvokeAcronisRequest

    with pytest.raises(ValidationError):
        InvokeAcronisRequest(customer_code="ACME", time_range=value)


# --- secrets in validation errors ------------------------------------------------------------


SECRET = "abcdefghijklmnopqrstuvwxyz-TAIL9876"


def test_auth_keys_that_do_not_validate_never_repeat_the_secret():
    with pytest.raises(ValidationError) as excinfo:
        AcronisAuthKeys.model_validate({"BASE_URL": "https://us5-cloud.acronis.com", "CLIENT_SECRET": SECRET})

    message = str(excinfo.value)
    assert "CLIENT_ID" in message
    assert "TAIL9876" not in message
    assert "input_value" not in message


def test_a_collection_payload_that_does_not_validate_never_repeats_a_credential():
    # pydantic shortens the input it quotes by its middle, so a credential last in it would show.
    for credential in ("client_secret", "wazuh_indexer_password"):
        data = {k: v for k, v in _payload().to_wire().items() if k not in ("customer_code", credential)}
        data[credential] = SECRET

        with pytest.raises(ValidationError) as excinfo:
            CollectAcronis.model_validate(data)

        message = str(excinfo.value)
        assert "customer_code" in message
        assert "TAIL9876" not in message
        assert "input_value" not in message


# --- what a collection answers ---------------------------------------------------------------

GOOD_KEYS = {"BASE_URL": "https://us5-cloud.acronis.com", "CLIENT_ID": "client-1", "CLIENT_SECRET": SECRET}


def _collect_one(monkeypatch, *, integration=True, keys=None, connector=None, module=None, request=None):
    """collect_acronis_for_customer with CoPilot's lookups and the module replaced."""
    from fastapi import HTTPException

    monkeypatch.setattr(acronis_routes, "get_customer_integration_response", AsyncMock(return_value=object()))
    found = AsyncMock(return_value=object() if integration else None)
    monkeypatch.setattr(acronis_routes, "find_customer_integration", found)

    def extract_auth_keys(customer_integration, service_name):
        if keys == "none":
            raise HTTPException(status_code=404, detail="No auth keys found for Acronis integration.")
        return dict(GOOD_KEYS if keys is None else keys)

    monkeypatch.setattr(acronis_routes, "extract_auth_keys", extract_auth_keys)

    async def get_connector_attribute(column_name, session=None, connector_name=None, connector_id=None):
        values = {"connector_url": "https://192.0.2.30:9200", "connector_extra_data": "12201"}
        value = values.get(column_name, f"{column_name}-value")
        return (connector or {}).get((connector_name or connector_id, column_name), value)

    monkeypatch.setattr(acronis_routes, "get_connector_attribute", get_connector_attribute)
    post = module or AsyncMock(return_value={"incidents": 2, "detections": 3, "alerts": 1})
    monkeypatch.setattr(acronis_routes, "post_to_copilot_acronis_module", post)
    request = request or InvokeAcronisRequest(customer_code="acme")
    response = asyncio.run(acronis_routes.collect_acronis_for_customer(request, object()))
    return types.SimpleNamespace(response=response, post=post, found=found)


def test_a_collection_answers_what_the_module_shipped(monkeypatch):
    run = _collect_one(monkeypatch)

    assert run.response.success is True
    assert (run.response.incidents, run.response.detections, run.response.alerts) == (2, 3, 1)
    assert run.post.call_args.kwargs["data"].client_secret.get_secret_value() == SECRET


def test_a_collection_is_always_of_the_acronis_integration(monkeypatch):
    run = _collect_one(monkeypatch, request=InvokeAcronisRequest(customer_code="acme", integration_name="Huntress"))

    assert run.found.call_args.args[1] == "Acronis"


def test_a_customer_without_an_acronis_integration_is_told_so(monkeypatch):
    run = _collect_one(monkeypatch, integration=False)

    assert (run.response.success, run.response.message) == (False, "The customer has no Acronis integration.")
    run.post.assert_not_called()


def test_a_customer_without_any_integration_is_told_the_same(monkeypatch):
    from fastapi import HTTPException

    post = AsyncMock()
    monkeypatch.setattr(
        acronis_routes,
        "get_customer_integration_response",
        AsyncMock(side_effect=HTTPException(status_code=404, detail="Customer integration settings not found.")),
    )
    monkeypatch.setattr(acronis_routes, "post_to_copilot_acronis_module", post)

    response = asyncio.run(acronis_routes.collect_acronis_for_customer(InvokeAcronisRequest(customer_code="acme"), object()))

    assert (response.success, response.message) == (False, "The customer has no Acronis integration.")
    post.assert_not_called()


def test_an_acronis_integration_without_auth_keys_is_told_so(monkeypatch):
    run = _collect_one(monkeypatch, keys="none")

    assert (run.response.success, run.response.message) == (False, "The customer's Acronis integration has no auth keys.")
    run.post.assert_not_called()


def test_auth_keys_that_are_not_valid_are_named_never_repeated(monkeypatch):
    run = _collect_one(monkeypatch, keys={"BASE_URL": "http://us5-cloud.acronis.com", "CLIENT_SECRET": SECRET})

    assert run.response.success is False
    assert run.response.message == "The customer's Acronis auth keys are not valid: BASE_URL, CLIENT_ID."
    run.post.assert_not_called()


def test_connector_settings_the_collection_needs_are_named(monkeypatch):
    run = _collect_one(monkeypatch, connector={("Event Shipper", "connector_url"): None})

    assert run.response.success is False
    assert run.response.message == "CoPilot's connectors are missing settings the collection needs: graylog_host."
    run.post.assert_not_called()


def test_the_modules_answer_is_passed_on(monkeypatch):
    failing = AsyncMock(
        side_effect=acronis_service.AcronisModuleError("The Acronis module answered HTTP 502: Could not read Acronis incidents"),
    )

    run = _collect_one(monkeypatch, module=failing)

    assert (run.response.success, run.response.message) == (False, "The Acronis module answered HTTP 502: Could not read Acronis incidents")


def test_an_unexpected_error_stays_in_the_log(monkeypatch):
    # A database error's text carries SQL.
    from loguru import logger
    from sqlalchemy.exc import OperationalError

    error = OperationalError("SELECT auth_value FROM integration_auth_keys", {}, Exception("Lock wait timeout exceeded"))
    monkeypatch.setattr(acronis_routes, "get_customer_integration_response", AsyncMock(side_effect=error))
    logged = []
    sink = logger.add(lambda message: logged.append(str(message)), level="ERROR")
    try:
        response = asyncio.run(acronis_routes.collect_acronis_for_customer(InvokeAcronisRequest(customer_code="acme"), object()))
    finally:
        logger.remove(sink)

    assert (response.success, response.message) == (False, "The Acronis collection failed unexpectedly; the reason is in CoPilot's log.")
    assert any("Lock wait timeout exceeded" in line for line in logged)


# --- the analyst route -----------------------------------------------------------------------


def test_the_talon_service_account_may_not_collect():
    # A collection acts with the customer's Acronis credentials.
    from app.connectors.talon.services.talon_service_account import (
        refuse_talon_service_account_dependency,
    )

    (route,) = [r for r in acronis_routes.module_acronis_router.routes if "POST" in r.methods]
    assert refuse_talon_service_account_dependency in [d.dependency for d in route.dependencies]


def test_a_customer_already_being_collected_is_not_collected_again_at_once(monkeypatch):
    # The module skips what the customer's index holds: two collections at once would both ship
    # what neither had shipped yet, and raise its alerts twice.
    from fastapi import HTTPException

    collect = AsyncMock()
    monkeypatch.setattr(acronis_routes, "collect_acronis_for_customer", collect)
    monkeypatch.setattr(acronis_routes.customer_access_handler, "enforce_customer_access", AsyncMock())

    async def scenario():
        async with acronis_service.collection_lock("ACME"):
            # Waiting for the lock would hang: fail instead.
            route = acronis_routes.collect_acronis_route(
                InvokeAcronisRequest(customer_code="acme"),
                current_user=object(),
                session=object(),
            )
            await asyncio.wait_for(route, timeout=5)

    with pytest.raises(HTTPException) as refused:
        asyncio.run(scenario())

    assert refused.value.status_code == 409
    assert refused.value.detail == "A collection of this customer's Acronis events is under way or has just ended. Try again later."
    collect.assert_not_called()


def test_the_route_collects_a_customer_nobody_is_collecting(monkeypatch):
    collect = AsyncMock(return_value=InvokeAcronisResponse(success=True, message="ok"))
    monkeypatch.setattr(acronis_routes, "collect_acronis_for_customer", collect)
    monkeypatch.setattr(acronis_routes.customer_access_handler, "enforce_customer_access", AsyncMock())

    response = asyncio.run(
        acronis_routes.collect_acronis_route(InvokeAcronisRequest(customer_code="acme"), current_user=object(), session=object()),
    )

    assert response.success is True
    assert not acronis_service.collection_lock("acme").locked()


# --- the job and the scheduler ---------------------------------------------------------------


def test_only_an_admin_may_run_pause_or_reschedule_the_job():
    # It collects every customer: an analyst would read other customers' failures in its answer.
    from fastapi import HTTPException

    from app.schedulers import scheduler
    from app.schedulers.routes.scheduler import ADMIN_ONLY_JOBS
    from app.schedulers.routes.scheduler import refuse_unless_admin_for

    job_id = "invoke_acronis_integration_collect"
    assert job_id in ADMIN_ONLY_JOBS
    assert scheduler.get_function_by_name(job_id) is invoke_acronis_module.invoke_acronis_integration_collect
    with pytest.raises(HTTPException) as refused:
        refuse_unless_admin_for(types.SimpleNamespace(role_id=2), job_id)
    assert refused.value.status_code == 403
    refuse_unless_admin_for(types.SimpleNamespace(role_id=1), job_id)


def test_the_job_skips_a_customer_being_collected_and_reads_it_next_run(monkeypatch):
    # Starting it right after another collection could read incidents shipped seconds earlier but
    # not indexed yet; the next run reads from the same cursor.
    monkeypatch.setattr(invoke_acronis_module, "utcnow", _Clock())
    cursors = _install_fake_db(monkeypatch, ["acme", "contoso"], cursors={"acme": NOW - timedelta(minutes=10)}).cursors
    collected = []

    async def _collect(request, _session):
        collected.append(request.customer_code)
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)

    async def scenario():
        async with acronis_service.collection_lock("ACME"):
            # Waiting for the lock would hang: fail instead.
            return await asyncio.wait_for(invoke_acronis_module.invoke_acronis_integration_collect(), timeout=5)

    response = asyncio.run(scenario())

    assert collected == ["contoso"]
    assert cursors == {"acme": NOW - timedelta(minutes=10), "contoso": NOW}
    assert response.message == "Acronis integration invoked for 1 customer(s); 1 skipped, being collected or just collected."


def _collect_through_the_module(monkeypatch, durations, shipped):
    """The job's collection through the real module client, with a module that takes `durations`
    seconds per customer and records each collection in `shipped`."""

    async def module(url, json, **kwargs):
        shipped.append(json["customer_code"])
        await asyncio.sleep(durations.get(json["customer_code"], 0))
        return _counts_answer(url)

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(module))

    async def _collect(request, _session):
        data = _payload(request.time_range).model_copy(update={"customer_code": request.customer_code})
        counts = await acronis_service.post_to_copilot_acronis_module(data)
        return InvokeAcronisResponse(success=True, message="ok", **counts)

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)


def test_two_runs_at_once_collect_each_customer_once(monkeypatch):
    # "Run now" calls the job directly, beside the scheduled run: the two go through the same list,
    # and the second must not collect a customer the first has just finished.
    _install_fake_db(monkeypatch, ["a", "b", "c"])
    shipped = []
    _collect_through_the_module(monkeypatch, {"a": 0.10, "b": 0.30, "c": 0.245}, shipped)

    async def scenario():
        scheduled = asyncio.create_task(invoke_acronis_module.invoke_acronis_integration_collect())
        await asyncio.sleep(0.05)
        manual = asyncio.create_task(invoke_acronis_module.invoke_acronis_integration_collect())
        await asyncio.gather(scheduled, manual)

    asyncio.run(scenario())

    assert sorted(shipped) == ["a", "b", "c"]


def test_the_job_leaves_a_customer_just_collected_by_an_analyst_to_its_next_run(monkeypatch):
    _install_fake_db(monkeypatch, ["acme", "contoso"])
    shipped = []
    _collect_through_the_module(monkeypatch, {}, shipped)

    async def scenario():
        await acronis_service.post_to_copilot_acronis_module(_payload())  # the analyst's, just ended
        return await invoke_acronis_module.invoke_acronis_integration_collect()

    response = asyncio.run(scenario())

    assert shipped == ["acme", "contoso"]
    assert response.message == "Acronis integration invoked for 1 customer(s); 1 skipped, being collected or just collected."


def test_the_job_skips_a_customer_whose_last_collection_it_gave_up_on(monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(acronis_service, "_monotonic", lambda: clock["now"], raising=False)
    monkeypatch.setattr(invoke_acronis_module, "utcnow", _Clock())
    _install_fake_db(monkeypatch, ["acme"])
    collected = []

    async def _collect(request, _session):
        collected.append(request.customer_code)
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    acronis_service._busy_until["acme"] = clock["now"] + 60

    asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())
    clock["now"] += 61
    asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert collected == ["acme"]


def test_a_customer_whose_last_collection_was_given_up_on_is_not_collected_by_the_route(monkeypatch):
    from fastapi import HTTPException

    collect = AsyncMock()
    monkeypatch.setattr(acronis_routes, "collect_acronis_for_customer", collect)
    monkeypatch.setattr(acronis_routes.customer_access_handler, "enforce_customer_access", AsyncMock())
    monkeypatch.setattr(acronis_service, "_monotonic", lambda: 1000.0, raising=False)
    acronis_service._busy_until["acme"] = 1060.0

    with pytest.raises(HTTPException) as refused:
        asyncio.run(
            acronis_routes.collect_acronis_route(InvokeAcronisRequest(customer_code="ACME"), current_user=object(), session=object()),
        )

    assert refused.value.status_code == 409
    collect.assert_not_called()


def test_a_customer_not_collected_for_more_than_a_day_is_read_for_the_last_day_and_the_run_says_so(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(invoke_acronis_module, "utcnow", clock)
    cursors = _install_fake_db(
        monkeypatch,
        ["acme", "contoso"],
        cursors={"acme": NOW - timedelta(hours=30), "contoso": NOW - timedelta(minutes=10)},
    ).cursors
    asked = {}

    async def _collect(request, _session):
        asked[request.customer_code] = request.time_range
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert asked == {"acme": "-1440m", "contoso": "-15m"}
    assert cursors == {"acme": NOW, "contoso": NOW}  # collected: the next run reads as usual
    assert str(excinfo.value) == (
        "Acronis collection may have missed events for 1 of 2 customer(s): acme: no successful collection for 30 h, "
        "and one collection reads at most the last 24 hours, so events from before them may not have been collected"
    )


@pytest.mark.parametrize(
    "since_deploy, reported",
    [
        (timedelta(minutes=10), False),  # the last day reaches back to the Deploy
        (timedelta(hours=23, minutes=55), False),
        (timedelta(hours=30), True),  # deployed Monday, first success Tuesday afternoon
    ],
)
def test_a_customer_never_collected_since_its_deploy_is_reported_once_the_day_no_longer_reaches_it(monkeypatch, since_deploy, reported):
    monkeypatch.setattr(invoke_acronis_module, "utcnow", _Clock())
    cursors = _install_fake_db(monkeypatch, ["acme"], deployed={"acme": NOW - since_deploy}).cursors
    asked = []

    async def _collect(request, _session):
        asked.append(request.time_range)
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)

    if reported:
        with pytest.raises(RuntimeError) as excinfo:
            asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())
        assert "acme: no successful collection for 30 h" in str(excinfo.value)
    else:
        asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())
    assert asked == ["-1440m"]  # a new customer reads the last day either way
    assert cursors == {"acme": NOW}


@pytest.mark.parametrize(
    "age, reported",
    [
        (timedelta(hours=23, minutes=55), False),  # the whole overlap still fits in a day
        (timedelta(hours=23, minutes=56), True),  # part of it does not
    ],
)
def test_only_a_customer_whose_read_could_not_reach_its_last_one_is_reported(monkeypatch, age, reported):
    monkeypatch.setattr(invoke_acronis_module, "utcnow", _Clock())
    _install_fake_db(monkeypatch, ["acme"], cursors={"acme": NOW - age})

    async def _collect(request, _session):
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)

    if reported:
        with pytest.raises(RuntimeError) as excinfo:
            asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())
        assert "acme: no successful collection for 23 h 56 min" in str(excinfo.value)
    else:
        assert asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect()).success is True


def test_a_run_with_failures_and_missed_events_says_both(monkeypatch):
    monkeypatch.setattr(invoke_acronis_module, "utcnow", _Clock())
    _install_fake_db(monkeypatch, ["acme", "broken"], cursors={"acme": NOW - timedelta(hours=30)})

    async def _collect(request, _session):
        if request.customer_code == "broken":
            return InvokeAcronisResponse(success=False, message="The customer has no Acronis integration.")
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert str(excinfo.value).startswith(
        "Acronis collection failed for 1 of 2 customer(s): broken: The customer has no Acronis integration. "
        "Acronis collection may have missed events for 1 of 2 customer(s): acme: ",
    )
