"""The follow-up runner's pure parts + enrichment-search execution against a fake indexer."""

import asyncio
from datetime import datetime

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.entities import EntityType
from app.correlation.services.followup import build_corpus
from app.correlation.services.followup import build_corpus_rule
from app.correlation.services.followup import incident_pivot_values
from app.correlation.services.followup import is_expensive_query
from app.correlation.services.followup import run_followups
from app.correlation.services.followup import seed_rules
from tests.correlation_support import wazuh_event

TACTICS = {"T1003": ["Credential Access"], "T1021": ["Lateral Movement"]}


def resolver(mitre_ids):
    return [t for mid in mitre_ids for t in TACTICS.get(mid.split(".")[0], [])]


def raw_rule(rid, query="data_win_system_eventID:1", story=None, mitre=None, product=None, correlation=None, data_source=None):
    return {
        "id": rid,
        "name": rid.upper(),
        "graylog": {"query": query},
        "tags": {"analytic_story": story or [], "mitre_attack_id": mitre or [], "product": product or []},
        "data_source": data_source or [],
        "correlation": correlation,
    }


def test_build_corpus_rule_reads_the_corpus_shape_and_resolves_tactics():
    built = build_corpus_rule(raw_rule("r1", story=["Ransomware"], mitre=["T1003.001"], product=["windows"]), resolver)
    assert built.id == "r1" and built.graylog_query == "data_win_system_eventID:1"
    assert built.analytic_story == ("Ransomware",)
    assert built.tactics == {"Credential Access"}  # resolved from T1003 via the matrix
    assert built.product == ("windows",)


def test_build_corpus_rule_is_none_without_a_graylog_query():
    assert build_corpus_rule({"id": "r1", "name": "R1"}, resolver) is None
    assert build_corpus_rule({"id": "r1", "graylog": {"query": ""}}, resolver) is None


def test_build_corpus_carries_the_correlation_block_and_flags_expensive_rules():
    rules = [raw_rule("a", correlation={"related_rules": ["b"]}), raw_rule("b", query="full_log:/evil.*/")]
    corpus = build_corpus(rules, resolver)
    assert corpus["a"].correlation == {"related_rules": ["b"]}
    assert corpus["b"].expensive is True
    assert is_expensive_query("full_log:/x/") and not is_expensive_query('data_win_system_eventID:"1"')


def _incident_from(search_id, **event_fields):
    facts = AlertFacts(1, "00001", "A CoPilot Search alert", datetime(2026, 10, 1, 10), wazuh_event(**event_fields), search_id=search_id)
    result = correlate([facts], {})
    return result.incidents[0]


def test_seed_rules_are_the_searches_that_fired_in_the_incident():
    incident = _incident_from("rdp-001")
    corpus = build_corpus([raw_rule("rdp-001"), raw_rule("other")], resolver)
    assert [r.id for r in seed_rules(incident, corpus)] == ["rdp-001"]


def test_pivot_values_gather_the_incidents_host_user_and_ip():
    incident = _incident_from("rdp-001", host="WS-01", ip="10.0.0.5", data_win_eventdata_user="CORP\\jdoe")
    values = incident_pivot_values(incident)
    assert values[EntityType.HOST] == {"ws-01"}
    assert values[EntityType.IP] == {"10.0.0.5"}
    assert values[EntityType.USER] == {"jdoe"}


def test_an_incident_with_no_search_has_no_seeds():
    facts = AlertFacts(1, "00001", "WAZUH SYSLOG LEVEL ALERT", datetime(2026, 10, 1, 10), wazuh_event())
    incident = correlate([facts], {}).incidents[0]
    assert seed_rules(incident, build_corpus([raw_rule("rdp-001")], resolver)) == []


#: Stands in for ``document_access.customer_filter_for``'s clause: what keeps a hunt to one customer.
ACME = {"bool": {"should": [{"terms": {"agent_labels_customer.keyword": ["acme"]}}], "minimum_should_match": 1}}


class _FakeES:
    """Records the query_string and the filters of every search and returns a fixed hit count."""

    def __init__(self, hits=3):
        self.hits = hits
        self.queries = []
        self.filters = []

    async def search(self, index, body, **kw):
        self.queries.append(body["query"]["bool"]["must"][0]["query_string"]["query"])
        self.filters.append(body["query"]["bool"]["filter"])
        return {"hits": {"total": {"value": self.hits}, "hits": []}}


def test_run_followups_runs_authored_enrichment_searches_scoped_to_the_incident():
    seed = raw_rule("s1", product=["windows"], data_source=["Sysmon EventID 1"])
    seed["correlation"] = {
        "enrichment_searches": [
            {"name": "All Sysmon on this host", "query": "data_win_system_eventID:*", "pivot_on": ["host"], "window": "2h"},
        ],
    }
    corpus = build_corpus([seed], resolver)
    incident = _incident_from("s1", host="WS-01")
    es = _FakeES(hits=5)

    run = asyncio.run(run_followups(es, incident, corpus, customer_filter=ACME, sample_size=1))
    enrich = [r for r in run.results if r.candidate.source == "enrichment"]
    assert len(enrich) == 1
    assert enrich[0].hits == 5
    # the authored query was ANDed with the host scope, not run fleet-wide
    assert enrich[0].query.startswith("(data_win_system_eventID:*) AND (")
    assert 'agent_name:"ws-01"' in enrich[0].query
    assert 'data_win_system_computer:"ws-01"' in enrich[0].query


def test_enrichment_search_is_skipped_when_the_incident_lacks_its_pivot_entity():
    seed = raw_rule("s1", product=["windows"])
    seed["correlation"] = {
        "enrichment_searches": [
            {"name": "By user", "query": "data_office365_Operation:*", "pivot_on": ["user"]},
        ],
    }
    corpus = build_corpus([seed], resolver)
    incident = _incident_from("s1", host="WS-01")  # a host, but no user
    run = asyncio.run(run_followups(_FakeES(), incident, corpus, customer_filter=ACME))
    enrich = [r for r in run.results if r.candidate.source == "enrichment"]
    assert len(enrich) == 1 and enrich[0].error and enrich[0].hits == 0


def test_run_followups_runs_a_tetragon_enrichment_search_scoped_to_the_linux_host():
    # the Linux (Tetragon) enrichment path end to end: an authored process_exec search, scoped to the host.
    from tests.correlation_fixtures import tetragon_exec_event

    seed = raw_rule("tetra-rule-001", query="data_process_exec_process_binary:*", product=["linux"], data_source=["Tetragon"])
    seed["correlation"] = {
        "enrichment_searches": [
            {"name": "All process exec on this host", "query": "data_process_exec_process_binary:*", "pivot_on": ["host"], "window": "2h"},
        ],
    }
    corpus = build_corpus([seed], resolver)
    facts = AlertFacts(
        1,
        "acme",
        "TETRAGON EXEC",
        datetime(2026, 10, 1, 10),
        tetragon_exec_event(),
        asset_name="k8s-node-1",
        search_id="tetra-rule-001",
    )
    incident = correlate([facts], {}).incidents[0]
    es = _FakeES(hits=6)

    run = asyncio.run(run_followups(es, incident, corpus, customer_filter=ACME, sample_size=1))
    enrich = [r for r in run.results if r.candidate.source == "enrichment"]
    assert len(enrich) == 1 and enrich[0].hits == 6
    assert enrich[0].query.startswith("(data_process_exec_process_binary:*) AND (")
    assert 'agent_name:"k8s-node-1"' in enrich[0].query  # scoped to the Linux host, not fleet-wide


def test_summarize_keeps_the_whole_matched_document():
    # A follow-up hunt's hit is the real log, inspectable in full -- not a curated projection.
    from app.correlation.services.followup import _MAX_SAMPLE_VALUE
    from app.correlation.services.followup import _summarize

    hit = {
        "_index": "wazuh-alerts-4.x-2026.11.10",
        "_id": "abc123",
        "_source": {
            "timestamp": "2026-11-10T12:00:00Z",
            "agent_name": "ws-01",
            "data_win_eventdata_commandLine": "powershell -enc ZQBjAGgAbwA=",
            "data_win_eventdata_hashes": "SHA256=DEAD",
            "nested": {"a": 1},
            "big": "x" * (_MAX_SAMPLE_VALUE + 50),
        },
    }
    doc = _summarize(hit)
    # every source field survives -- the full log
    assert doc["agent_name"] == "ws-01"
    assert doc["data_win_eventdata_commandLine"].startswith("powershell -enc")
    assert doc["data_win_eventdata_hashes"] == "SHA256=DEAD"
    # index/id carried for provenance
    assert doc["_index"].startswith("wazuh-alerts") and doc["_id"] == "abc123"
    # nested structures stringified (flat, JSON-safe table), pathological values clipped
    assert isinstance(doc["nested"], str) and '"a": 1' in doc["nested"]
    assert len(doc["big"]) == _MAX_SAMPLE_VALUE + 1 and doc["big"].endswith("…")


# --- tenancy and the hunt plan (the scheduled engine, #1316) ----------------------------------------


def _enrichment_corpus(window="2h"):
    seed = raw_rule("s1", product=["windows"], data_source=["Sysmon EventID 1"])
    seed["correlation"] = {
        "related_rules": ["s2"],
        "enrichment_searches": [
            {"name": "All Sysmon on this host", "query": "data_win_system_eventID:*", "pivot_on": ["host"], "window": window},
        ],
    }
    return build_corpus([seed, raw_rule("s2", product=["windows"])], resolver)


def test_every_hunt_search_is_filtered_to_the_incidents_customer():
    # The alert indices hold every customer's logs and a host name is no tenant key: each search carries
    # the customer's clause beside its time range, so another customer's WS-01 is never a hit.
    es = _FakeES(hits=2)
    incident = _incident_from("s1", host="WS-01")
    run = asyncio.run(run_followups(es, incident, _enrichment_corpus(), customer_filter=ACME))
    assert len(run.results) == 2 and len(es.filters) == 2
    for filters in es.filters:
        assert ACME in filters
        assert any("range" in clause for clause in filters)


def test_a_hunt_without_its_customers_filter_is_refused_before_any_search():
    es = _FakeES()
    incident = _incident_from("s1", host="WS-01")
    for missing in ({}, None):
        try:
            asyncio.run(run_followups(es, incident, _enrichment_corpus(), customer_filter=missing))
        except ValueError:
            pass
        else:
            raise AssertionError("a hunt ran without a customer filter")
    assert es.queries == []


def test_the_hunt_plan_names_what_is_searched_and_when_its_windows_close():
    from datetime import timedelta

    from app.correlation.services.followup import plan_hunt

    incident = _incident_from("s1", host="WS-01")
    corpus = _enrichment_corpus(window="2h")
    plan = plan_hunt(incident, corpus, ACME)
    assert {s.candidate.rule_id for s in plan.searches} == {"s2", "enrichment:s1:all-sysmon-on-this-host"}
    # the default pivot window is an hour each side; the enrichment search's own is two
    assert plan.window_end == incident.last_seen + timedelta(hours=2)
    # one digest for the same searches...
    assert plan_hunt(incident, corpus, ACME).inputs == plan.inputs
    # ...and another as soon as the searches, their window, the customer's filter or the sample size differ
    assert plan_hunt(incident, _enrichment_corpus(window="3h"), ACME).inputs != plan.inputs
    assert plan_hunt(incident, corpus, {"term": {"customer_code": "other"}}).inputs != plan.inputs
    assert plan_hunt(incident, corpus, ACME, sample_size=5).inputs != plan.inputs
    later = _incident_from("s1", host="WS-02")
    assert plan_hunt(later, corpus, ACME).inputs != plan.inputs


def test_the_hunt_digest_does_not_depend_on_the_order_the_seeds_come_in():
    # seed_rules builds the seeds from a set: their order differs between processes, the digest must not.
    from app.correlation.services import followup as followup_module
    from app.correlation.services.followup import plan_hunt

    seeds_a = raw_rule("a1", story=["Story"], product=["windows"])
    seeds_b = raw_rule("b1", story=["Story"], product=["windows"])
    corpus = build_corpus([seeds_a, seeds_b, raw_rule("c1", story=["Story"], product=["windows"])], resolver)
    f1 = AlertFacts(1, "acme", "A", datetime(2026, 10, 1, 10), wazuh_event(host="WS-01"), search_id="a1", asset_name="WS-01")
    f2 = AlertFacts(
        2,
        "acme",
        "B",
        datetime(2026, 10, 1, 10, 5),
        wazuh_event(host="WS-01", rule_id="92001"),
        search_id="b1",
        asset_name="WS-01",
    )
    incident = correlate([f1, f2], {}).incidents[0]
    original = followup_module.seed_rules
    try:
        followup_module.seed_rules = lambda inc, cor: list(reversed(sorted(original(inc, cor), key=lambda r: r.id)))
        reversed_plan = plan_hunt(incident, corpus, ACME)
        followup_module.seed_rules = lambda inc, cor: sorted(original(inc, cor), key=lambda r: r.id)
        sorted_plan = plan_hunt(incident, corpus, ACME)
    finally:
        followup_module.seed_rules = original
    assert reversed_plan.seeds == sorted_plan.seeds == ["a1", "b1"]
    assert reversed_plan.inputs == sorted_plan.inputs


def test_a_hunt_records_what_it_searched_and_when():
    from app.correlation.services.followup import plan_hunt

    incident = _incident_from("s1", host="WS-01")
    corpus = _enrichment_corpus()
    started = datetime(2026, 10, 2, 9, 0)
    run = asyncio.run(run_followups(_FakeES(), incident, corpus, customer_filter=ACME, now=started))
    plan = plan_hunt(incident, corpus, ACME)
    assert run.inputs == plan.inputs and run.window_end == plan.window_end
    assert run.hunted_at == started
