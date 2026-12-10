"""The correlation tick orchestration (collect-less core), over fakes — no indexer, no MinIO."""

import asyncio
from datetime import timedelta

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.scoring import Band
from app.correlation.services.followup import NO_SCOPE_ERROR
from app.correlation.services.followup import build_corpus
from app.correlation.services.followup import plan_hunt
from app.correlation.services.persistence import CorrelationStore
from app.correlation.services.persistence import InMemoryObjectStore
from app.correlation.services.tick import TickPolicy
from app.correlation.services.tick import hunt_is_final
from app.correlation.services.tick import run_tick
from tests.correlation_support import at
from tests.correlation_support import wazuh_event


def _customer_filter(code):
    """A stand-in for ``document_access.customer_filter_for``: what matters is that it is the customer's own."""
    return {"bool": {"should": [{"terms": {"agent_labels_customer.keyword": [code]}}], "minimum_should_match": 1}}


ACME = _customer_filter("acme")
FILTERS = {"acme": ACME}


def _resolver(mitre_ids):
    return []


def _raw(rid, enrichment=None, story=None):
    return {
        "id": rid,
        "name": rid.upper(),
        "graylog": {"query": "data_win_system_eventID:1"},
        "tags": {"analytic_story": story or [], "mitre_attack_id": [], "product": ["windows"]},
        "data_source": ["Sysmon"],
        "correlation": {"enrichment_searches": enrichment} if enrichment else None,
    }


def _corpus():
    return build_corpus(
        [
            _raw("cred-dump-001", enrichment=[{"name": "all sysmon on host", "query": "data_win_system_eventID:*", "pivot_on": ["host"]}]),
            _raw("lateral-rdp-001"),
        ],
        _resolver,
    )


def _two_alerts():
    f1 = AlertFacts(
        101,
        "acme",
        "CRED DUMP",
        at(0),
        wazuh_event(technique="T1003", tactics="Credential Access"),
        asset_name="WS-01",
        severity="High",
        search_id="cred-dump-001",
        copilot_alert_id=5001,
    )
    f2 = AlertFacts(
        102,
        "acme",
        "LATERAL RDP",
        at(minutes=10),
        wazuh_event(technique="T1021", tactics="Lateral Movement", rule_id="92000"),
        asset_name="WS-01",
        severity="High",
        search_id="lateral-rdp-001",
        copilot_alert_id=5002,
    )
    return [f1, f2]


class _FakeES:
    def __init__(self, hits=4, raise_on_search=False):
        self.hits = hits
        self.raise_on_search = raise_on_search
        self.queries = []
        #: (query, the search's filter clauses), per search
        self.searches = []

    async def search(self, index, body, **kw):
        if self.raise_on_search:
            raise RuntimeError("indexer down")
        query = body["query"]["bool"]["must"][0]["query_string"]["query"]
        self.queries.append(query)
        self.searches.append((query, body["query"]["bool"]["filter"]))
        return {"hits": {"total": {"value": self.hits}, "hits": []}}


_ALL_BANDS = TickPolicy(hunt_bands=frozenset(Band))


def test_tick_correlates_hunts_and_persists():
    es = _FakeES(hits=4)
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        result = await run_tick(
            facts=_two_alerts(),
            identities={},
            corpus=_corpus(),
            es=es,
            store=store,
            customer_filters=FILTERS,
            policy=_ALL_BANDS,
            run_id="tick-1",
        )
        assert result.incident_count == 1
        assert result.hunted == 1 and result.with_hits == 1
        assert result.customers == ["acme"]
        # the authored enrichment search ran, scoped to the host
        assert any('agent_name:"ws-01"' in q for q in es.queries)
        # and the run was persisted with the follow-up embedded
        incident = await store.load_incident("acme", "tick-1", 0)
        assert incident["followup"]["with_hits"] == 1
        manifest = await store.load_manifest("acme", "tick-1")
        assert manifest["incident_count"] == 1

    asyncio.run(go())


def test_tick_skips_the_hunt_for_low_band_incidents():
    # a lone benign alert with no tactics scores Low -> default policy does not hunt it
    f = AlertFacts(
        301,
        "acme",
        "NOISE",
        at(0),
        wazuh_event(level=3, tactics="", technique=""),
        asset_name="WS-01",
        severity="Low",
        search_id="noise-001",
    )
    es = _FakeES()
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        # confirm it really is Low, so the assertion below means what it says
        band = correlate([f], {}).scores[0].band
        assert band is Band.LOW
        result = await run_tick(facts=[f], identities={}, corpus=_corpus(), es=es, store=store, customer_filters=FILTERS, run_id="tick-low")
        assert result.incident_count == 1 and result.hunted == 0
        assert es.queries == []  # no follow-up search ran
        incident = await store.load_incident("acme", "tick-low", 0)
        assert incident["followup"] is None  # persisted, but no hunt

    asyncio.run(go())


def test_tick_fails_open_when_the_indexer_errors():
    es = _FakeES(raise_on_search=True)
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        result = await run_tick(
            facts=_two_alerts(),
            identities={},
            corpus=_corpus(),
            es=es,
            store=store,
            customer_filters=FILTERS,
            policy=_ALL_BANDS,
            run_id="tick-err",
        )
        # the hunt was attempted but every search errored -> no hits, yet the run still persisted
        assert result.incident_count == 1 and result.hunted == 1 and result.with_hits == 0
        incident = await store.load_incident("acme", "tick-err", 0)
        assert incident is not None
        followup = incident["followup"]
        assert followup["with_hits"] == 0 and all(r["error"] for r in followup["results"])

    asyncio.run(go())


def test_tick_builds_talon_handoffs_when_asked():
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        result = await run_tick(
            facts=_two_alerts(),
            identities={},
            corpus=_corpus(),
            es=_FakeES(hits=4),
            store=store,
            customer_filters=FILTERS,
            policy=_ALL_BANDS,
            run_id="tick-h",
            build_handoffs=True,
        )
        assert result.incident_count == 1 and result.hunted == 1
        assert len(result.handoffs) == 1
        handoff = result.handoffs[0]
        assert handoff["schema"] == "correlation.handoff.v1"
        assert handoff["run_id"] == "tick-h"
        assert handoff["followup"]["searches_with_hits"] == 1
        # default: no hand-offs built
        plain = await run_tick(
            facts=_two_alerts(),
            identities={},
            corpus=_corpus(),
            es=_FakeES(),
            store=store,
            customer_filters=FILTERS,
            policy=_ALL_BANDS,
            run_id="tick-h2",
        )
        assert plain.handoffs == []

    asyncio.run(go())


def test_tick_is_repeatable_each_call_is_its_own_run():
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        await run_tick(
            facts=_two_alerts(),
            identities={},
            corpus=_corpus(),
            es=_FakeES(),
            store=store,
            customer_filters=FILTERS,
            policy=_ALL_BANDS,
            run_id="run-a",
        )
        await run_tick(
            facts=_two_alerts(),
            identities={},
            corpus=_corpus(),
            es=_FakeES(),
            store=store,
            customer_filters=FILTERS,
            policy=_ALL_BANDS,
            run_id="run-b",
        )
        runs = await store.list_runs("acme")
        assert {m["run_id"] for m in runs} == {"run-a", "run-b"}

    asyncio.run(go())


# --- tenancy: every hunt is its customer's --------------------------------------


def _customer_alerts(customer, host, agent_id, ip, minutes, first_id):
    """The two-alert pattern of ``_two_alerts`` on one customer's host, starting ``minutes`` past BASE."""
    event = dict(host=host, agent_id=agent_id, ip=ip)
    return [
        AlertFacts(
            first_id,
            customer,
            "CRED DUMP",
            at(minutes=minutes),
            wazuh_event(technique="T1003", tactics="Credential Access", **event),
            asset_name=host,
            severity="High",
            search_id="cred-dump-001",
            copilot_alert_id=first_id + 5000,
        ),
        AlertFacts(
            first_id + 1,
            customer,
            "LATERAL RDP",
            at(minutes=minutes + 10),
            wazuh_event(technique="T1021", tactics="Lateral Movement", rule_id="92000", **event),
            asset_name=host,
            severity="High",
            search_id="lateral-rdp-001",
            copilot_alert_id=first_id + 5001,
        ),
    ]


#: One incident per customer, alike but for their time: gamma's is the newest, acme's the oldest.
HOSTS = {"acme": "ws-01", "beta": "ws-02", "gamma": "ws-03"}
THREE_FILTERS = {code: _customer_filter(code) for code in HOSTS}


def _three_customers():
    return (
        _customer_alerts("acme", "WS-01", "017", "10.0.0.5", 0, 100)
        + _customer_alerts("beta", "WS-02", "018", "10.0.0.6", 20, 200)
        + _customer_alerts("gamma", "WS-03", "019", "10.0.0.7", 40, 300)
    )


def _host_in(query):
    found = [code for code, host in HOSTS.items() if f'agent_name:"{host}"' in query]
    assert len(found) == 1, query
    return found[0]


def test_every_hunt_search_is_filtered_to_its_incidents_customer():
    es = _FakeES(hits=1)
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        result = await run_tick(
            facts=_three_customers(),
            identities={},
            corpus=_corpus(),
            es=es,
            store=store,
            customer_filters=THREE_FILTERS,
            policy=_ALL_BANDS,
            run_id="tick-t",
        )
        assert result.incident_count == 3 and result.hunted == 3
        assert {_host_in(query) for query, _ in es.searches} == set(HOSTS)
        for query, filters in es.searches:
            customer = _host_in(query)
            # the search carries its own customer's clause, and no other customer's
            assert THREE_FILTERS[customer] in filters
            assert all(THREE_FILTERS[other] not in filters for other in HOSTS if other != customer)

    asyncio.run(go())


def test_an_incident_whose_customer_has_no_filter_is_stored_without_a_hunt():
    async def go():
        for filters in ({}, {"acme": {}}, {"beta": _customer_filter("beta")}):
            es = _FakeES()
            store = CorrelationStore(InMemoryObjectStore())
            result = await run_tick(
                facts=_two_alerts(),
                identities={},
                corpus=_corpus(),
                es=es,
                store=store,
                customer_filters=filters,
                policy=_ALL_BANDS,
                run_id="tick-nf",
            )
            assert result.incident_count == 1 and result.hunted == 0
            assert es.queries == []  # never a search over every customer's logs
            incident = await store.load_incident("acme", "tick-nf", 0)
            assert incident is not None and incident["followup"] is None

    asyncio.run(go())


# --- a finished hunt is reused ----------------------------------------------------

#: The incident's last alert is at 09:10, so its searches' window closes at 10:10 (a 1 h pivot
#: window) and settles at 10:40 (``TickPolicy.settle``). 12:00 is well after.
SETTLED = at(hours=3)


async def _tick(store, es, *, now, previous=None, filters=FILTERS, policy=_ALL_BANDS, facts=None):
    return await run_tick(
        facts=facts if facts is not None else _two_alerts(),
        identities={},
        corpus=_corpus(),
        es=es,
        store=store,
        customer_filters=filters,
        previous=previous,
        policy=policy,
        now=now,
    )


def test_a_settled_hunt_is_reused_by_the_next_tick_instead_of_searching_again():
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        first = await _tick(store, _FakeES(hits=4), now=SETTLED)
        assert first.hunted == 1 and first.reused == 0
        previous = await store.latest_followups("acme")
        assert len(previous) == 1

        es = _FakeES(hits=99)
        second = await _tick(store, es, now=SETTLED + timedelta(hours=1), previous=previous)
        assert second.hunted == 0 and second.reused == 1
        assert es.queries == []
        assert second.run_id != first.run_id
        followup = (await store.load_incident("acme", second.run_id, 0))["followup"]
        assert followup["incident_id"] == 0
        assert followup["hunted_at"] == SETTLED.isoformat()  # the first tick's hunt, as it was
        assert [r["hits"] for r in followup["results"]] == [4]
        # and a third tick reuses it again, from the second run
        third = await _tick(store, _FakeES(), now=SETTLED + timedelta(hours=2), previous=await store.latest_followups("acme"))
        assert third.hunted == 0 and third.reused == 1

    asyncio.run(go())


def test_a_hunt_made_before_its_window_settled_runs_again():
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        await _tick(store, _FakeES(), now=at(minutes=30))  # the window is still open
        es = _FakeES()
        second = await _tick(store, es, now=SETTLED, previous=await store.latest_followups("acme"))
        assert second.hunted == 1 and second.reused == 0
        assert es.queries

    asyncio.run(go())


def test_a_hunt_that_met_an_indexer_error_runs_again():
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        await _tick(store, _FakeES(raise_on_search=True), now=SETTLED)
        es = _FakeES(hits=2)
        second = await _tick(store, es, now=SETTLED + timedelta(hours=1), previous=await store.latest_followups("acme"))
        assert second.hunted == 1 and second.reused == 0
        assert es.queries

    asyncio.run(go())


def test_a_changed_customer_filter_means_new_searches():
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        await _tick(store, _FakeES(), now=SETTLED)
        # e.g. a Microsoft 365 tenant added to the customer since
        wider = {"acme": {"bool": {"should": [ACME, {"terms": {"data_office365_OrganizationId.keyword": ["t-1"]}}]}}}
        es = _FakeES()
        second = await _tick(store, es, now=SETTLED + timedelta(hours=1), previous=await store.latest_followups("acme"), filters=wider)
        assert second.hunted == 1 and second.reused == 0
        assert all(wider["acme"] in filters for _, filters in es.searches)

    asyncio.run(go())


def _plan(corpus=None):
    incident = correlate(_two_alerts(), {}).incidents[0]
    return plan_hunt(incident, _corpus() if corpus is None else corpus, ACME)


def test_a_hunt_counts_as_final_only_once_its_window_has_settled():
    plan = _plan()
    settle = TickPolicy().settle
    settled = plan.window_end + settle
    later = settled + timedelta(days=1)
    for hunted_at, final in ((settled - timedelta(seconds=1), False), (settled, True), (settled + timedelta(hours=5), True)):
        record = {"inputs": plan.inputs, "hunted_at": hunted_at.isoformat(), "results": [{"error": None}]}
        assert hunt_is_final(record, plan, later, settle) is final, hunted_at


def test_a_hunt_is_not_reused_for_other_searches_an_indexer_error_or_an_unreadable_time():
    plan = _plan()
    settle = TickPolicy().settle
    hunted_at = plan.window_end + settle + timedelta(minutes=5)
    now = hunted_at + timedelta(hours=1)
    good = {"inputs": plan.inputs, "hunted_at": hunted_at.isoformat(), "results": [{"error": None}, {"error": NO_SCOPE_ERROR}]}
    # a search with no entity to scope it gives the same answer every time: no reason to search again
    assert hunt_is_final(good, plan, now, settle)
    assert not hunt_is_final({**good, "inputs": "another plan"}, plan, now, settle)
    assert not hunt_is_final({**good, "results": [{"error": "ConnectionTimeout: read timed out"}]}, plan, now, settle)
    assert not hunt_is_final({**good, "hunted_at": None}, plan, now, settle)
    assert not hunt_is_final({**good, "hunted_at": "yesterday"}, plan, now, settle)
    # hunted after "now": a clock that went back is not trusted
    assert not hunt_is_final(good, plan, hunted_at - timedelta(minutes=1), settle)


def test_a_plan_with_nothing_to_search_is_final_whenever_it_was_made():
    plan = _plan(corpus={})  # no CoPilot Search in the corpus fired: no seeds, nothing to search
    assert plan.searches == [] and plan.window_end is None
    assert hunt_is_final({"inputs": plan.inputs, "hunted_at": None, "results": []}, plan, SETTLED, TickPolicy().settle)


# --- the cap on hunts per tick -----------------------------------------------------


def test_the_hunt_cap_takes_the_most_urgent_incident_and_defers_the_rest():
    es = _FakeES()
    store = CorrelationStore(InMemoryObjectStore())
    policy = TickPolicy(hunt_bands=frozenset(Band), max_hunts=1)

    async def go():
        result = await _tick(store, es, now=SETTLED, facts=_three_customers(), filters=THREE_FILTERS, policy=policy)
        assert result.incident_count == 3
        assert result.hunted == 1 and result.deferred == 2 and result.reused == 0
        # one band and score: the latest activity goes first, and gamma's alerts are the newest
        assert es.queries and {_host_in(q) for q in es.queries} == {"gamma"}
        for code in ("acme", "beta"):
            run = (await store.list_runs(code))[0]
            incident = await store.load_incident(code, run["run_id"], run["incident_ids"][0])
            assert incident["followup"] is None  # stored, waiting for a later tick's hunt

    asyncio.run(go())


def test_no_hunt_searches_with_a_cap_of_zero():
    es = _FakeES()
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        result = await _tick(store, es, now=SETTLED, policy=TickPolicy(hunt_bands=frozenset(Band), max_hunts=0))
        assert result.incident_count == 1 and result.hunted == 0 and result.deferred == 1
        assert es.queries == []

    asyncio.run(go())


def test_a_deferred_incident_keeps_its_earlier_hunt_of_the_same_searches():
    store = CorrelationStore(InMemoryObjectStore())
    still_open = at(minutes=55)  # no incident's window has closed: no hunt is final yet

    async def go():
        first = await _tick(store, _FakeES(hits=3), now=still_open, facts=_three_customers(), filters=THREE_FILTERS)
        assert first.hunted == 3
        previous = {}
        for code in HOSTS:
            previous.update(await store.latest_followups(code))
        assert len(previous) == 3

        es = _FakeES()
        policy = TickPolicy(hunt_bands=frozenset(Band), max_hunts=1)
        second = await _tick(
            store,
            es,
            now=still_open + timedelta(minutes=5),
            previous=previous,
            facts=_three_customers(),
            filters=THREE_FILTERS,
            policy=policy,
        )
        assert second.hunted == 1 and second.deferred == 2 and second.reused == 2
        assert {_host_in(q) for q in es.queries} == {"gamma"}
        for code in ("acme", "beta"):
            run = (await store.list_runs(code))[0]
            assert run["run_id"] == second.run_id
            incident = await store.load_incident(code, run["run_id"], run["incident_ids"][0])
            assert incident["followup"]["hunted_at"] == still_open.isoformat()
            assert incident["followup"]["incident_id"] == incident["incident_id"]

    asyncio.run(go())
