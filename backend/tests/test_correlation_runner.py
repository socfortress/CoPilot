"""The scheduled correlation run (``services/runner.py``) and its job, over fakes: no database, no indexer, no MinIO.

The runner's pieces that reach the outside (the customer list, the alerts, the identities, the
customer's filter, the rule caches, the indexer client, the store and the named lock) are replaced;
what is left is the real sequence: the switch, the lock, each customer in turn, reuse, the cap,
retention, and a failure that stops one customer but not the others.
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta

from loguru import logger

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.services import runner
from app.correlation.services.followup import build_corpus
from app.correlation.services.persistence import CorrelationStore
from app.correlation.services.persistence import InMemoryObjectStore
from app.correlation.services.persistence import new_run_id
from app.db import named_lock
from app.schedulers.services import invoke_correlation_engine as job
from tests.correlation_support import at
from tests.correlation_support import wazuh_event

#: Well after the alerts' search windows closed and settled, so a hunt made then is final.
SETTLED = at(hours=3)

HOSTS = {"acme": ("WS-01", "017", "10.0.0.5"), "beta": ("WS-02", "018", "10.0.0.6"), "gamma": ("WS-03", "019", "10.0.0.7")}


def _customer_filter(code):
    return {"bool": {"should": [{"terms": {"agent_labels_customer.keyword": [code]}}], "minimum_should_match": 1}}


def _alerts(code):
    """Two detections on one of the customer's hosts, ten minutes apart: one incident worth a hunt."""
    host, agent_id, ip = HOSTS.get(code, ("WS-09", "099", "10.0.0.9"))
    event = dict(host=host, agent_id=agent_id, ip=ip)
    return [
        AlertFacts(
            101,
            code,
            "CRED DUMP",
            at(0),
            wazuh_event(technique="T1003", tactics="Credential Access", **event),
            asset_name=host,
            severity="High",
            search_id="cred-dump-001",
            copilot_alert_id=5001,
        ),
        AlertFacts(
            102,
            code,
            "LATERAL RDP",
            at(minutes=10),
            wazuh_event(technique="T1021", tactics="Lateral Movement", rule_id="92000", **event),
            asset_name=host,
            severity="High",
            search_id="lateral-rdp-001",
            copilot_alert_id=5002,
        ),
    ]


def _corpus():
    def raw(rid, enrichment=None):
        return {
            "id": rid,
            "name": rid.upper(),
            "graylog": {"query": "data_win_system_eventID:1"},
            "tags": {"analytic_story": [], "mitre_attack_id": [], "product": ["windows"]},
            "data_source": ["Sysmon"],
            "correlation": {"enrichment_searches": enrichment} if enrichment else None,
        }

    return build_corpus(
        [
            raw("cred-dump-001", [{"name": "all sysmon on host", "query": "data_win_system_eventID:*", "pivot_on": ["host"]}]),
            raw("lateral-rdp-001"),
        ],
        lambda ids: [],
    )


class _ES:
    def __init__(self):
        self.searches = []
        self.closed = False

    async def search(self, index, body, **kw):
        self.searches.append(body)
        return {"hits": {"total": {"value": 2}, "hits": []}}

    async def close(self):
        self.closed = True


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class Engine:
    """The runner with its outside replaced: ``alerts`` maps each customer to its alerts of the week."""

    def __init__(self, monkeypatch, alerts, *, failing=(), lock=True):
        self.alerts = alerts
        self.failing = set(failing)
        self.store = CorrelationStore(InMemoryObjectStore())
        self.es = _ES()
        self.collected = []
        self.corpora = []
        self.locks = []

        monkeypatch.setenv(runner.ENABLED_ENV, "true")
        for name in (runner.WINDOW_ENV, runner.MAX_EVENTS_ENV, runner.MAX_HUNTS_ENV, runner.RETENTION_ENV):
            monkeypatch.delenv(name, raising=False)

        @asynccontextmanager
        async def fake_lock(prefix, label):
            self.locks.append(prefix)
            yield lock

        async def customer_codes(session):
            return list(self.alerts)

        async def nothing():
            return None

        async def indexer():
            return self.es

        def corpus_for(code):
            self.corpora.append(code)
            return _corpus()

        async def collect(es, indices, *, gte=None, customer_codes=None, max_events=20000):
            self.collected.append({"indices": tuple(indices), "gte": gte, "customer_codes": list(customer_codes), "max_events": max_events})
            if customer_codes[0] in self.failing:
                raise RuntimeError("indexer down")
            return list(self.alerts[customer_codes[0]])

        async def identities(session, es, customers):
            return {}

        async def customer_filter(codes, session):
            return _customer_filter(codes[0])

        monkeypatch.setattr(named_lock, "mysql_named_lock", fake_lock)
        monkeypatch.setattr(runner, "new_session", lambda: _Session())
        monkeypatch.setattr(runner, "customer_codes", customer_codes)
        monkeypatch.setattr(runner, "load_rule_caches", nothing)
        monkeypatch.setattr(runner, "get_store", lambda: self.store)
        monkeypatch.setattr(runner, "open_indexer", indexer)
        monkeypatch.setattr(runner, "corpus_for", corpus_for)
        monkeypatch.setattr(runner, "collect_alert_facts", collect)
        monkeypatch.setattr(runner, "load_identities", identities)
        monkeypatch.setattr(runner, "customer_filter", customer_filter)

    def run(self, now=SETTLED):
        return asyncio.run(runner.run_engine(now=now))

    def runs(self, code):
        return asyncio.run(self.store.list_runs(code))


def _query(body):
    return body["query"]["bool"]["must"][0]["query_string"]["query"]


# --- the switch and the lock ---------------------------------------------------------


def test_the_engine_does_nothing_unless_turned_on(monkeypatch):
    engine = Engine(monkeypatch, {"acme": _alerts("acme")})
    monkeypatch.delenv(runner.ENABLED_ENV)
    assert engine.run().outcome == "off"
    for value in ("", "false", "0", "no", "off", "maybe"):
        monkeypatch.setenv(runner.ENABLED_ENV, value)
        assert engine.run().outcome == "off"
    assert engine.locks == [] and engine.collected == [] and engine.es.searches == []
    for value in ("true", "1", "yes", "on", " TRUE "):
        monkeypatch.setenv(runner.ENABLED_ENV, value)
        assert runner.engine_enabled()


def test_another_replica_holding_the_lock_means_this_one_does_nothing(monkeypatch):
    engine = Engine(monkeypatch, {"acme": _alerts("acme")}, lock=False)
    assert engine.run().outcome == "locked"
    assert engine.locks == [runner.LOCK_PREFIX]
    assert engine.collected == [] and engine.runs("acme") == []


# --- each customer, its own -------------------------------------------------------------


def test_each_customer_is_correlated_from_its_own_alerts_and_hunted_within_its_own_logs(monkeypatch):
    engine = Engine(monkeypatch, {"acme": _alerts("acme"), "beta": _alerts("beta")})
    run = engine.run()
    assert run.outcome == "done" and not run.stopped_early
    assert [c.customer_code for c in run.customers] == ["acme", "beta"]
    assert all(c.error is None and c.events == 2 and c.incidents == 1 and c.hunted == 1 for c in run.customers)
    assert [c["customer_codes"] for c in engine.collected] == [["acme"], ["beta"]]
    assert all(c["indices"] == runner.EVENT_INDICES and c["gte"] == "now-7d" and c["max_events"] == 20000 for c in engine.collected)
    # the catalog plus the customer's own custom rules, never another customer's
    assert engine.corpora == ["acme", "beta"]
    assert engine.es.searches
    for body in engine.es.searches:
        code = "acme" if 'agent_name:"ws-01"' in _query(body) else "beta"
        assert _customer_filter(code) in body["query"]["bool"]["filter"]
        assert _customer_filter("beta" if code == "acme" else "acme") not in body["query"]["bool"]["filter"]
    for code in ("acme", "beta"):
        assert [m["run_id"] for m in engine.runs(code)] == [new_run_id(SETTLED)]
    assert engine.es.closed


def test_the_next_run_reuses_a_hunt_whose_searches_have_not_changed(monkeypatch):
    engine = Engine(monkeypatch, {"acme": _alerts("acme")})
    first = engine.run()
    assert first.customers[0].hunted == 1
    searched = len(engine.es.searches)
    second = engine.run(now=SETTLED + timedelta(hours=1))
    assert (second.customers[0].hunted, second.customers[0].reused) == (0, 1)
    assert len(engine.es.searches) == searched  # nothing searched again
    assert len(engine.runs("acme")) == 2


def test_the_window_and_the_hunt_cap_come_from_the_settings(monkeypatch):
    engine = Engine(monkeypatch, {"acme": _alerts("acme")})
    monkeypatch.setenv(runner.WINDOW_ENV, "3")
    monkeypatch.setenv(runner.MAX_HUNTS_ENV, "0")
    run = engine.run()
    assert engine.collected[0]["gte"] == "now-3d"
    assert (run.customers[0].hunted, run.customers[0].deferred) == (0, 1)
    assert engine.es.searches == []


def test_the_settings_are_read_within_their_bounds(monkeypatch):
    monkeypatch.setenv(runner.WINDOW_ENV, "14")
    monkeypatch.setenv(runner.MAX_EVENTS_ENV, "5000")
    monkeypatch.setenv(runner.MAX_HUNTS_ENV, "0")
    monkeypatch.setenv(runner.RETENTION_ENV, "90")
    assert runner.EngineSettings.from_env() == runner.EngineSettings(window_days=14, max_events=5000, max_hunts=0, retention_days=90)
    # out of bounds, not a number, empty: the default, never a wider window or no cap
    monkeypatch.setenv(runner.WINDOW_ENV, "365")
    monkeypatch.setenv(runner.MAX_EVENTS_ENV, "lots")
    monkeypatch.setenv(runner.MAX_HUNTS_ENV, "-1")
    monkeypatch.setenv(runner.RETENTION_ENV, "")
    assert runner.EngineSettings.from_env() == runner.EngineSettings()


def test_a_week_with_more_alerts_than_the_cap_is_flagged(monkeypatch):
    engine = Engine(monkeypatch, {"acme": _alerts("acme")})
    result = asyncio.run(
        runner.run_customer(
            "acme",
            es=engine.es,
            store=engine.store,
            corpus=_corpus(),
            settings=runner.EngineSettings(max_events=2),
            now=SETTLED,
        ),
    )
    assert result.capped and result.events == 2 and result.incidents == 1


def test_a_customer_without_alerts_is_not_correlated_but_its_old_runs_are_pruned(monkeypatch):
    engine = Engine(monkeypatch, {"acme": []})
    old = SETTLED - timedelta(days=60)
    for hours in range(5):
        moment = old - timedelta(hours=hours)
        asyncio.run(engine.store.save_run(correlate(_alerts("acme"), {}), run_id=new_run_id(moment), now=moment))
    customer = engine.run().customers[0]
    assert customer.run_id is None and customer.events == 0 and customer.incidents == 0
    assert customer.pruned == 2  # the newest three runs stay, whatever their age
    assert len(engine.runs("acme")) == 3
    assert engine.es.searches == []


# --- failures --------------------------------------------------------------------------


def test_one_customers_failure_does_not_stop_the_others(monkeypatch):
    engine = Engine(monkeypatch, {code: _alerts(code) for code in ("acme", "beta", "gamma")}, failing={"beta"})
    run = engine.run()
    assert run.outcome == "done" and not run.stopped_early
    by_code = {c.customer_code: c for c in run.customers}
    assert by_code["beta"].error == "RuntimeError" and by_code["beta"].run_id is None
    assert by_code["acme"].incidents == 1 and by_code["gamma"].incidents == 1
    assert engine.runs("beta") == []


def test_three_customers_failing_in_a_row_end_the_run(monkeypatch):
    codes = ("c1", "c2", "c3", "c4")
    engine = Engine(monkeypatch, {code: _alerts(code) for code in codes}, failing=set(codes))
    run = engine.run()
    assert run.outcome == "done" and run.stopped_early
    assert [c.customer_code for c in run.customers] == ["c1", "c2", "c3"]
    assert [c["customer_codes"] for c in engine.collected] == [["c1"], ["c2"], ["c3"]]  # c4 waits for the next run
    assert engine.es.closed


def test_a_failure_before_any_customer_fails_the_run_without_raising(monkeypatch):
    engine = Engine(monkeypatch, {"acme": _alerts("acme")})

    async def no_indexer():
        raise RuntimeError("No Wazuh-Indexer connector found in the database")

    monkeypatch.setattr(runner, "open_indexer", no_indexer)
    assert engine.run().outcome == "failed"
    assert engine.collected == []


# --- the scheduler job ---------------------------------------------------------------------


def _logged(call):
    messages = []
    sink = logger.add(lambda message: messages.append(str(message)), level="INFO")
    try:
        asyncio.run(call())
    finally:
        logger.remove(sink)
    return messages


def test_the_job_logs_what_the_run_did(monkeypatch):
    Engine(monkeypatch, {"acme": _alerts("acme"), "beta": _alerts("beta")}, failing={"beta"})
    messages = _logged(job.invoke_correlation_engine)
    assert any("2 customer(s), 1 incident(s), 1 hunted, 0 reused, 0 deferred" in m and "failed: ['beta']" in m for m in messages)


def test_the_job_never_raises_into_the_scheduler(monkeypatch):
    async def broken():
        raise RuntimeError("boom")

    monkeypatch.setattr(job, "run_engine", broken)
    messages = _logged(job.invoke_correlation_engine)
    assert any("the run failed: RuntimeError: boom" in m for m in messages)
