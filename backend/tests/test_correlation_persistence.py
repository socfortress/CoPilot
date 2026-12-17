"""Phase D: serializing correlated incidents + follow-up runs, and the schema-free store.

Pure serialization (``domain.serialize``) is tested directly; the store
(``services.persistence.CorrelationStore``) is tested over an ``InMemoryObjectStore`` so
nothing here touches MinIO or the network — the same rule as the rest of the engine's tests.
"""

import asyncio
import json
from datetime import datetime
from datetime import timedelta

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.followup import FollowupCandidate
from app.correlation.domain.followup import Priority
from app.correlation.domain.linking import Link
from app.correlation.domain.linking import LinkType
from app.correlation.domain.linking import Strength
from app.correlation.domain.scoring import score_incident
from app.correlation.domain.serialize import SCHEMA_VERSION
from app.correlation.domain.serialize import group_record
from app.correlation.domain.serialize import incident_copilot_alert_ids
from app.correlation.domain.serialize import incident_record
from app.correlation.domain.serialize import incident_summary
from app.correlation.domain.serialize import link_record
from app.correlation.domain.serialize import score_record
from app.correlation.services.followup import FollowupResult
from app.correlation.services.followup import FollowupRun
from app.correlation.services.persistence import CorrelationStore
from app.correlation.services.persistence import InMemoryObjectStore
from app.correlation.services.persistence import followup_run_record
from app.correlation.services.persistence import new_run_id
from app.correlation.services.persistence import run_time
from tests.correlation_support import at
from tests.correlation_support import wazuh_event


def _fact(alert_id, title, when, search_id, copilot_alert_id, **event):
    return AlertFacts(
        alert_id,
        "acme",
        title,
        when,
        wazuh_event(**event),
        asset_name="WS-01",
        severity="High",
        search_id=search_id,
        copilot_alert_id=copilot_alert_id,
    )


def _two_alert_correlation():
    """Two different detections on one host, 10 min apart — one linked incident."""
    f1 = _fact(101, "CRED DUMP", at(0), "cred-dump-001", 5001, technique="T1003", tactics="Credential Access")
    f2 = _fact(102, "LATERAL RDP", at(minutes=10), "lateral-rdp-001", 5002, technique="T1021", tactics="Lateral Movement", rule_id="92000")
    return correlate([f1, f2], {})


def _run(coro):
    return asyncio.run(coro)


# --- pure serialization ----------------------------------------------------


def test_incident_record_is_json_safe_and_carries_the_core_fields():
    result = _two_alert_correlation()
    incident = result.incidents[0]
    record = incident_record(incident, result.scores[incident.id], run_id="r1")

    # JSON-safe: no enums, datetimes or dataclasses leak through.
    assert json.loads(json.dumps(record)) == record

    assert record["schema_version"] == SCHEMA_VERSION
    assert record["run_id"] == "r1"
    assert record["customer_code"] == "acme"
    assert record["first_seen"] == "2026-10-01T09:00:00"
    assert record["last_seen"] == "2026-10-01T09:10:00"
    assert record["alert_count"] == 2
    assert "search:cred-dump-001" in record["detections"]
    assert record["tactics"] == ["Credential Access", "Lateral Movement"]
    # the link back to the real CoPilot alerts is preserved
    assert record["copilot_alert_ids"] == [5001, 5002]
    assert record["score"]["band"] in {"low", "medium", "high", "critical"}
    assert record["followup"] is None


def test_group_record_names_the_detection_and_its_alerts():
    result = _two_alert_correlation()
    group = result.incidents[0].groups[0]
    rec = group_record(group)
    assert rec["subject"] == "host:ws-01"  # hosts are normalized to lowercase
    assert rec["detection"]["search"] in {"cred-dump-001", "lateral-rdp-001"}
    assert rec["detection"]["key"].startswith("search:")
    assert rec["alert_count"] == 1
    assert rec["severity"] == "High"
    assert all(isinstance(t, str) for t in rec["tactics"])
    assert rec["copilot_alert_ids"] and all(isinstance(i, int) for i in rec["copilot_alert_ids"])


def test_group_record_carries_a_representative_raw_log():
    # Each detection node ships one real log inline (the most recent occurrence's event), so an
    # analyst can see what fired without leaving the tab, plus the alert id it came from.
    result = _two_alert_correlation()
    group = result.incidents[0].groups[0]
    rec = group_record(group)
    ev = rec["sample_event"]
    assert isinstance(ev, dict) and ev
    assert ev["agent_name"] == "WS-01"  # the original (un-normalized) event, as ingested
    assert "rule_mitre_id" in ev and "data_win_system_eventID" in ev
    assert ev["_copilot_alert_id"] in {5001, 5002}  # links straight to the real CoPilot alert
    assert json.loads(json.dumps(rec)) == rec  # JSON-safe for the store


def test_incident_record_exposes_entity_pivots():
    # host/user/IP pivots the UI turns into a scoped jump to Event Search, each with a query that
    # matches the entity across every source's field names.
    result = _two_alert_correlation()
    rec = incident_record(result.incidents[0])
    pivots = rec["pivots"]
    assert isinstance(pivots, list) and pivots
    host = next((p for p in pivots if p["type"] == "host"), None)
    assert host is not None
    assert host["value"] == "ws-01"  # normalized (lowercase), matched case-insensitively by the index
    assert 'agent_name:"ws-01"' in host["query"]  # matches across source field names
    assert host["query"].startswith("(") and " OR " in host["query"]
    assert all(isinstance(p[k], str) for p in pivots for k in ("type", "value", "query"))
    assert json.loads(json.dumps(rec)) == rec  # JSON-safe for the store


def test_link_record_flattens_type_strength_and_time():
    link = Link(0, 1, LinkType.PROCESS_LINEAGE, "{guid}", at(minutes=10))
    assert link_record(link) == {
        "a": 0,
        "b": 1,
        "type": "process_lineage",
        "key": "{guid}",
        "at": "2026-10-01T09:10:00",
        "strength": int(Strength.STRONG),
    }


def test_score_record_keeps_every_factor():
    result = _two_alert_correlation()
    incident = result.incidents[0]
    score = score_incident(incident, result.noise)
    rec = score_record(score)
    assert rec["score"] == score.score and rec["band"] == score.band.value
    assert len(rec["factors"]) == len(score.factors)
    assert {"name", "points", "detail"} <= set(rec["factors"][0])


def test_incident_summary_is_light():
    result = _two_alert_correlation()
    incident = result.incidents[0]
    record = incident_record(incident, result.scores[incident.id], run_id="r1")
    summary = incident_summary(record)
    # the heavy fields are not in the summary row
    assert "groups" not in summary and "links" not in summary
    assert summary["incident_id"] == incident.id
    assert summary["score"] == record["score"]["score"]
    assert summary["band"] == record["score"]["band"]
    assert summary["copilot_alert_ids"] == [5001, 5002]


def test_incident_copilot_alert_ids_are_deduplicated_and_sorted():
    # one CoPilot alert id shared by two occurrences (ingest merged them) must appear once
    f1 = _fact(201, "A", at(0), "s-a", 7001, technique="T1003")
    f2 = _fact(202, "A", at(minutes=5), "s-a", 7001, technique="T1003")
    incident = correlate([f1, f2], {}).incidents[0]
    assert incident_copilot_alert_ids(incident) == [7001]


# --- follow-up projection --------------------------------------------------


def _followup_run(incident_id=0):
    hit = FollowupResult(
        FollowupCandidate(
            "enrichment:s:all-sysmon",
            "All Sysmon on host",
            "data_win_system_eventID:*",
            "authored",
            Priority.ENRICHMENT,
            False,
            "enrichment",
            ("host",),
            "2h",
        ),
        '(data_win_system_eventID:*) AND (agent_name:"ws-01")',
        5,
        [{"_index": "wazuh-alerts", "agent_name": "ws-01"}],
    )
    miss = FollowupResult(
        FollowupCandidate("lateral-rdp-001", "Lateral RDP", "rule_id:92000", "same analytic story", Priority.STORY, False),
        '(rule_id:92000) AND (agent_name:"ws-01")',
        0,
    )
    return FollowupRun(incident_id, "acme", 'agent_name:"ws-01"', ["cred-dump-001"], [hit, miss])


def test_followup_run_record_projects_each_search_and_counts_hits():
    rec = followup_run_record(_followup_run())
    assert rec["incident_id"] == 0 and rec["customer_code"] == "acme"
    assert rec["result_count"] == 2 and rec["with_hits"] == 1
    enrich = next(r for r in rec["results"] if r["source"] == "enrichment")
    assert enrich["pivot_on"] == ["host"] and enrich["window"] == "2h" and enrich["hits"] == 5
    assert enrich["samples"][0]["agent_name"] == "ws-01"
    assert json.loads(json.dumps(rec)) == rec  # JSON-safe


# --- the store (over an in-memory object store) -----------------------------


def test_save_run_round_trips_each_incident_and_writes_a_manifest():
    result = _two_alert_correlation()
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        run_id = await store.save_run(result, run_id="run-1")
        assert run_id == "run-1"
        manifest = await store.load_manifest("acme", "run-1")
        assert manifest["incident_count"] == len(result.incidents)
        assert manifest["incident_ids"] == sorted(i.id for i in result.incidents)

        for incident in result.incidents:
            loaded = await store.load_incident("acme", "run-1", incident.id)
            expected = incident_record(incident, result.scores[incident.id], run_id="run-1")
            assert loaded == expected

        rows = await store.list_incidents("acme", "run-1")
        assert [r["incident_id"] for r in rows] == sorted(i.id for i in result.incidents)
        assert all("groups" not in r for r in rows)  # summaries, not full records

        runs = await store.list_runs("acme")
        assert [m["run_id"] for m in runs] == ["run-1"]

    _run(go())


def test_save_run_embeds_the_followup_hunt_in_its_incident():
    result = _two_alert_correlation()
    incident = result.incidents[0]
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        await store.save_run(result, run_id="run-2", followups={incident.id: _followup_run(incident.id)})
        loaded = await store.load_incident("acme", "run-2", incident.id)
        assert loaded["followup"]["with_hits"] == 1
        assert loaded["followup"]["results"][0]["source"] in {"enrichment", "corpus"}
        # the summary row carries the hit count without the full results
        rows = await store.list_incidents("acme", "run-2")
        mine = next(r for r in rows if r["incident_id"] == incident.id)
        assert mine["followup_hits"] == 1

    _run(go())


def test_runs_are_tenant_isolated():
    a = _fact(301, "A", at(0), "s-a", 8001, technique="T1003")
    b = AlertFacts(
        302,
        "beta",
        "B",
        at(0),
        wazuh_event(host="SRV-9", technique="T1003"),
        asset_name="SRV-9",
        severity="High",
        search_id="s-b",
        copilot_alert_id=8002,
    )
    result = correlate([a, b], {})
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        await store.save_run(result, run_id="run-3")
        acme_runs = await store.list_runs("acme")
        beta_runs = await store.list_runs("beta")
        assert [m["run_id"] for m in acme_runs] == ["run-3"]
        assert [m["run_id"] for m in beta_runs] == ["run-3"]
        # acme's run lists only acme's incidents; beta's only beta's
        acme_rows = await store.list_incidents("acme", "run-3")
        beta_rows = await store.list_incidents("beta", "run-3")
        assert {i for r in acme_rows for i in r["copilot_alert_ids"]} == {8001}
        assert {i for r in beta_rows for i in r["copilot_alert_ids"]} == {8002}

    _run(go())


def test_delete_run_removes_the_manifest_incidents_and_summaries():
    result = _two_alert_correlation()
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        await store.save_run(result, run_id="run-4")
        removed = await store.delete_run("acme", "run-4")
        assert removed > 0
        assert await store.load_manifest("acme", "run-4") is None
        assert await store.list_incidents("acme", "run-4") == []
        assert await store.list_runs("acme") == []

    _run(go())


def test_new_run_id_is_chronologically_sortable():
    earlier = new_run_id(datetime(2026, 10, 1, 9, 0, 0))
    later = new_run_id(datetime(2026, 10, 1, 9, 0, 1))
    assert earlier < later


# --- the alert index, the run listing and what the scheduler reads back ----------------


class _CountingStore(InMemoryObjectStore):
    """Records what a read touched, to show the alert lookup reads one index, not every summary."""

    def __init__(self):
        super().__init__()
        self.reads = []
        self.listed = []

    async def get_json(self, key):
        self.reads.append(key)
        return await super().get_json(key)

    async def list_prefix(self, prefix):
        self.listed.append(prefix)
        return await super().list_prefix(prefix)


def test_save_run_writes_the_alert_index_and_the_manifests_alert_id_range():
    mem = InMemoryObjectStore()
    store = CorrelationStore(mem)

    async def go():
        await store.save_run(_two_alert_correlation(), run_id="run-5")
        index = await mem.get_json("acme/runs/run-5/alerts.json")
        assert index["run_id"] == "run-5" and index["alerts"] == {"5001": 0, "5002": 0}
        manifest = await store.load_manifest("acme", "run-5")
        assert (manifest["alert_count"], manifest["alert_id_min"], manifest["alert_id_max"]) == (2, 5001, 5002)

    _run(go())


def test_find_incident_for_alert_reads_the_alert_index_not_every_summary():
    mem = _CountingStore()
    store = CorrelationStore(mem)

    async def go():
        await store.save_run(_two_alert_correlation(), run_id="run-6")
        mem.reads.clear()
        hit = await store.find_incident_for_alert("acme", 5002)
        assert hit["run_id"] == "run-6" and hit["incident"]["incident_id"] == 0
        assert "acme/runs/run-6/alerts.json" in mem.reads
        assert not any(key.endswith(".sum.json") for key in mem.reads)
        assert mem.listed == []  # the runs are listed one level deep, never object by object

        # an alert outside the run's id range: the run is skipped without reading its index
        mem.reads.clear()
        assert await store.find_incident_for_alert("acme", 9999) is None
        assert mem.reads == ["acme/runs/run-6/manifest.json"]

    _run(go())


def test_find_incident_for_alert_answers_none_for_an_alert_in_range_but_in_no_incident():
    f1 = _fact(101, "CRED DUMP", at(0), "cred-dump-001", 5001, technique="T1003", tactics="Credential Access")
    f2 = _fact(102, "LATERAL RDP", at(minutes=10), "lateral-rdp-001", 5005, technique="T1021", tactics="Lateral Movement", rule_id="92000")
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        await store.save_run(correlate([f1, f2], {}), run_id="run-7")
        assert await store.find_incident_for_alert("acme", 5003) is None
        assert (await store.find_incident_for_alert("acme", 5005))["run_id"] == "run-7"

    _run(go())


def test_find_incident_for_alert_reads_the_summaries_of_a_run_stored_before_the_index():
    mem = InMemoryObjectStore()
    store = CorrelationStore(mem)

    async def go():
        await store.save_run(_two_alert_correlation(), run_id="run-8")
        # what a run stored by the first release looks like: no index, no alert range
        await mem.remove("acme/runs/run-8/alerts.json")
        manifest = await store.load_manifest("acme", "run-8")
        for key in ("alert_count", "alert_id_min", "alert_id_max"):
            manifest.pop(key)
        await mem.put_json("acme/runs/run-8/manifest.json", manifest)

        hit = await store.find_incident_for_alert("acme", 5001)
        assert hit["run_id"] == "run-8" and hit["incident"]["incident_id"] == 0
        assert await store.find_incident_for_alert("acme", 5003) is None

    _run(go())


def test_find_incident_for_alert_answers_from_the_newest_run():
    store = CorrelationStore(InMemoryObjectStore())
    older, newer = new_run_id(at(hours=1)), new_run_id(at(hours=2))

    async def go():
        await store.save_run(_two_alert_correlation(), run_id=older)
        await store.save_run(_two_alert_correlation(), run_id=newer)
        assert (await store.find_incident_for_alert("acme", 5001))["run_id"] == newer

    _run(go())


def test_list_runs_leaves_out_a_run_that_never_finished():
    mem = InMemoryObjectStore()
    store = CorrelationStore(mem)

    async def go():
        await store.save_run(_two_alert_correlation(), run_id="run-9")
        await store.save_run(_two_alert_correlation(), run_id="run-10")
        await mem.remove("acme/runs/run-10/manifest.json")  # the process died before the manifest
        assert [m["run_id"] for m in await store.list_runs("acme")] == ["run-9"]

    _run(go())


def test_the_in_memory_store_lists_one_level_of_directories():
    mem = InMemoryObjectStore()

    async def go():
        await mem.put_json("acme/runs/r1/manifest.json", {})
        await mem.put_json("acme/runs/r1/incidents/0.json", {})
        await mem.put_json("acme/runs/r2/incidents/0.json", {})
        await mem.put_json("acme/other.json", {})
        await mem.put_json("acmecorp/runs/r9/manifest.json", {})
        assert await mem.list_dirs("acme/runs/") == ["acme/runs/r1/", "acme/runs/r2/"]
        assert await mem.list_dirs("acme/") == ["acme/runs/"]
        assert await mem.list_dirs("nobody/") == []

    _run(go())


def _hunt(incident_id=0, inputs="digest-1", hunted_at=None):
    run = _followup_run(incident_id)
    return FollowupRun(
        run.incident_id,
        run.customer_code,
        run.scope,
        run.seeds,
        run.results,
        inputs=inputs,
        window_end=at(hours=1),
        hunted_at=hunted_at or at(hours=2),
    )


def test_a_hunt_record_carries_what_a_later_run_needs_to_reuse_it():
    rec = followup_run_record(_hunt(hunted_at=datetime(2026, 10, 1, 11, 0, 0, 123456)))
    assert rec["inputs"] == "digest-1"
    assert rec["window_end"] == "2026-10-01T10:00:00"
    assert rec["hunted_at"] == "2026-10-01T11:00:00"  # whole seconds, like every stored time
    assert json.loads(json.dumps(rec)) == rec


def test_latest_followups_maps_the_newest_runs_hunts_by_what_they_searched():
    result = _two_alert_correlation()
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        assert await store.latest_followups("acme") == {}
        await store.save_run(result, run_id=new_run_id(at(hours=1)), followups={0: _hunt(inputs="old")})
        await store.save_run(result, run_id=new_run_id(at(hours=2)), followups={0: _hunt(inputs="new")})
        found = await store.latest_followups("acme")
        assert list(found) == ["new"]  # only the newest run is read
        assert found["new"]["hunted_at"] == "2026-10-01T11:00:00"
        # an incident stored without a hunt, or with a hunt from before ``inputs``, gives nothing to reuse
        await store.save_run(result, run_id=new_run_id(at(hours=3)))
        assert await store.latest_followups("acme") == {}
        await store.save_run(result, run_id=new_run_id(at(hours=4)), followups={0: _hunt(inputs="")})
        assert await store.latest_followups("acme") == {}

    _run(go())


def test_save_run_embeds_a_reused_hunt_under_the_new_incident_id():
    result = _two_alert_correlation()
    store = CorrelationStore(InMemoryObjectStore())
    earlier = followup_run_record(_hunt(incident_id=7))

    async def go():
        await store.save_run(result, run_id="run-11", reused={0: earlier})
        followup = (await store.load_incident("acme", "run-11", 0))["followup"]
        assert followup["incident_id"] == 0
        assert {k: v for k, v in followup.items() if k != "incident_id"} == {k: v for k, v in earlier.items() if k != "incident_id"}
        assert earlier["incident_id"] == 7  # the earlier record itself is left as it was
        # a fresh hunt wins over a reused one
        await store.save_run(result, run_id="run-12", followups={0: _hunt(inputs="fresh")}, reused={0: earlier})
        assert (await store.load_incident("acme", "run-12", 0))["followup"]["inputs"] == "fresh"

    _run(go())


# --- retention ------------------------------------------------------------------------


NOW = datetime(2026, 10, 31, 12, 0, 0)


async def _runs_at(store, *moments):
    result = _two_alert_correlation()
    for moment in moments:
        await store.save_run(result, run_id=new_run_id(moment), now=moment)


async def _kept(store):
    return sorted((await store._run_ids("acme")), reverse=True)


def test_run_time_reads_back_the_time_new_run_id_wrote():
    moment = datetime(2026, 10, 31, 11, 22, 33, 444555)
    assert run_time(new_run_id(moment)) == moment
    assert run_time("run-1") is None and run_time("") is None


def test_prune_keeps_the_newest_runs_then_the_newest_run_of_each_day_within_retention():
    store = CorrelationStore(InMemoryObjectStore())
    hour = timedelta(hours=1)

    async def go():
        await _runs_at(
            store,
            NOW - hour,  # the newest three, whatever their day
            NOW - 2 * hour,
            NOW - 3 * hour,
            NOW - 4 * hour,  # same day as the three: deleted
            datetime(2026, 10, 30, 23, 0),  # the newest of its day: kept
            datetime(2026, 10, 30, 22, 0),  # deleted
            datetime(2026, 10, 15, 5, 0),  # kept
            datetime(2026, 9, 25, 5, 0),  # older than 30 days: deleted
        )
        pruned = await store.prune_runs("acme", keep_recent=3, keep_days=30, now=NOW)
        assert pruned == 3
        assert await _kept(store) == [
            new_run_id(m) for m in (NOW - hour, NOW - 2 * hour, NOW - 3 * hour, datetime(2026, 10, 30, 23, 0), datetime(2026, 10, 15, 5, 0))
        ]
        # a second pass deletes nothing more
        assert await store.prune_runs("acme", keep_recent=3, keep_days=30, now=NOW) == 0

    _run(go())


def test_prune_keeps_the_newest_runs_even_past_the_retention():
    # the engine was off for weeks: its last runs are still what the alert pages read
    store = CorrelationStore(InMemoryObjectStore())
    old = NOW - timedelta(days=60)

    async def go():
        await _runs_at(store, *(old - timedelta(hours=h) for h in range(5)))
        assert await store.prune_runs("acme", keep_recent=3, keep_days=30, now=NOW) == 2
        assert await _kept(store) == [new_run_id(old - timedelta(hours=h)) for h in range(3)]

    _run(go())


def test_prune_deletes_a_run_that_never_finished_only_after_the_grace_period():
    mem = InMemoryObjectStore()
    store = CorrelationStore(mem)
    stale, recent = NOW - timedelta(hours=7), NOW - timedelta(minutes=10)

    async def go():
        await _runs_at(store, stale, recent)
        for moment in (stale, recent):
            await mem.remove(f"acme/runs/{new_run_id(moment)}/manifest.json")
        assert await store.prune_runs("acme", keep_recent=3, keep_days=30, now=NOW) == 1
        assert await _kept(store) == [new_run_id(recent)]  # may still be being written

    _run(go())


def test_prune_never_touches_a_run_it_did_not_name():
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        await store.save_run(_two_alert_correlation(), run_id="replay-2026-09")
        await _runs_at(store, *(NOW - timedelta(days=d) for d in range(40, 45)))
        await store.prune_runs("acme", keep_recent=1, keep_days=1, now=NOW)
        assert "replay-2026-09" in await _kept(store)

    _run(go())


def test_prune_is_per_customer():
    a = _fact(301, "A", at(0), "s-a", 8001, technique="T1003")
    b = AlertFacts(
        302,
        "beta",
        "B",
        at(0),
        wazuh_event(host="SRV-9", technique="T1003"),
        asset_name="SRV-9",
        severity="High",
        copilot_alert_id=8002,
    )
    store = CorrelationStore(InMemoryObjectStore())

    async def go():
        result = correlate([a, b], {})
        for days in (40, 41, 42, 43):
            moment = NOW - timedelta(days=days)
            await store.save_run(result, run_id=new_run_id(moment), now=moment)
        assert await store.prune_runs("acme", keep_recent=1, keep_days=30, now=NOW) == 3
        assert len(await store.list_runs("acme")) == 1
        assert len(await store.list_runs("beta")) == 4  # untouched

    _run(go())
