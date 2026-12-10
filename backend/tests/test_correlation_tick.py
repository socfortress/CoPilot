"""The correlation tick orchestration (collect-less core), over fakes — no indexer, no MinIO."""

import asyncio

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.scoring import Band
from app.correlation.services.followup import build_corpus
from app.correlation.services.persistence import CorrelationStore
from app.correlation.services.persistence import InMemoryObjectStore
from app.correlation.services.tick import TickPolicy
from app.correlation.services.tick import run_tick
from tests.correlation_support import at
from tests.correlation_support import wazuh_event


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

    async def search(self, index, body, **kw):
        if self.raise_on_search:
            raise RuntimeError("indexer down")
        self.queries.append(body["query"]["bool"]["must"][0]["query_string"]["query"])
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
        result = await run_tick(facts=[f], identities={}, corpus=_corpus(), es=es, store=store, run_id="tick-low")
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
            policy=_ALL_BANDS,
            run_id="tick-h2",
        )
        assert plain.handoffs == []

    asyncio.run(go())


def test_tick_is_repeatable_each_call_is_its_own_run():
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        await run_tick(facts=_two_alerts(), identities={}, corpus=_corpus(), es=_FakeES(), store=store, policy=_ALL_BANDS, run_id="run-a")
        await run_tick(facts=_two_alerts(), identities={}, corpus=_corpus(), es=_FakeES(), store=store, policy=_ALL_BANDS, run_id="run-b")
        runs = await store.list_runs("acme")
        assert {m["run_id"] for m in runs} == {"run-a", "run-b"}

    asyncio.run(go())
