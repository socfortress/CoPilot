"""Selecting related CoPilot Searches and scoping them to an incident (no I/O)."""

from datetime import datetime
from datetime import timedelta

from app.correlation.domain.entities import EntityType
from app.correlation.domain.followup import CorpusRule
from app.correlation.domain.followup import Priority
from app.correlation.domain.followup import SelectionPolicy
from app.correlation.domain.followup import canonical_tactic
from app.correlation.domain.followup import enrichment_candidates
from app.correlation.domain.followup import forward_tactics
from app.correlation.domain.followup import select_followups
from app.correlation.domain.pivot import PivotPolicy
from app.correlation.domain.pivot import escape_lucene
from app.correlation.domain.pivot import followup_query
from app.correlation.domain.pivot import pivot_window
from app.correlation.domain.pivot import scope_clause


def rule(rid, name="R", query="*", story=(), tactics=(), product=(), data_source=(), correlation=None, expensive=False):
    return CorpusRule(rid, name, query, tuple(story), frozenset(tactics), tuple(data_source), tuple(product), correlation, expensive)


def corpus(*rules):
    return {r.id: r for r in rules}


# --- tactic ordering


def test_canonical_tactic_accepts_any_spelling():
    assert canonical_tactic("command-and-control") == "Command and Control"
    assert canonical_tactic("CredentialAccess") == "Credential Access"
    assert canonical_tactic("not a tactic") is None


def test_forward_tactics_look_from_the_earliest_stage_onward():
    forward = forward_tactics(["Credential Access", "Defense Evasion"])  # earliest is Defense Evasion
    assert "Defense Evasion" in forward and "Lateral Movement" in forward and "Impact" in forward
    assert "Execution" not in forward  # before Defense Evasion
    assert forward_tactics(["nonsense"]) == frozenset()


# --- selection


def test_explicit_related_rules_win_and_the_seed_is_excluded():
    seed = rule("seed", correlation={"related_rules": ["r1"]})
    picked = select_followups([seed], corpus(seed, rule("r1"), rule("r2")))
    assert [(c.rule_id, c.priority) for c in picked] == [("r1", Priority.EXPLICIT)]


def test_same_story_members_are_selected():
    seed = rule("seed", story=["Ransomware"])
    picked = select_followups([seed], corpus(seed, rule("r1", story=["Ransomware"]), rule("r2", story=["Phishing"])))
    assert {c.rule_id for c in picked} == {"r1"}
    assert picked[0].reason == "same analytic story: Ransomware"


def test_forward_tactic_rules_need_a_shared_product():
    seed = rule("seed", tactics=["Credential Access"], product=["windows"])
    win = rule("win", tactics=["Lateral Movement"], product=["windows"])
    lin = rule("lin", tactics=["Lateral Movement"], product=["linux"])
    picked = select_followups([seed], corpus(seed, win, lin))
    assert {c.rule_id for c in picked} == {"win"}
    assert picked[0].priority is Priority.TACTIC
    # with the guard off, the Linux rule comes in too
    both = select_followups([seed], corpus(seed, win, lin), SelectionPolicy(tactic_requires_shared_product=False))
    assert {c.rule_id for c in both} == {"win", "lin"}


def test_a_rule_reachable_two_ways_takes_the_higher_priority():
    seed = rule("seed", story=["S"], tactics=["Execution"], product=["windows"], correlation={"related_rules": ["r1"]})
    r1 = rule("r1", story=["S"], tactics=["Persistence"], product=["windows"])
    picked = select_followups([seed], corpus(seed, r1))
    assert [(c.rule_id, c.priority) for c in picked] == [("r1", Priority.EXPLICIT)]


def test_related_rules_accept_both_bare_ids_and_authored_dicts():
    bare = rule("s1", correlation={"related_rules": ["r1"]})
    authored = rule("s2", correlation={"related_rules": [{"id": "r1", "name": "R1", "reason": "x"}]})
    assert [c.rule_id for c in select_followups([bare], corpus(bare, rule("r1")))] == ["r1"]
    assert [c.rule_id for c in select_followups([authored], corpus(authored, rule("r1")))] == ["r1"]


def test_enrichment_searches_become_candidates_carrying_their_own_query():
    seed = rule(
        "seed",
        correlation={
            "enrichment_searches": [
                {"name": "All Sysmon on host", "query": "data_win_system_eventID:*", "pivot_on": ["host"], "window": "1h"},
                {"name": "missing query is dropped", "pivot_on": ["host"]},
            ],
        },
    )
    cands = enrichment_candidates([seed])
    assert len(cands) == 1
    c = cands[0]
    assert c.source == "enrichment" and c.priority is Priority.ENRICHMENT
    assert c.graylog_query == "data_win_system_eventID:*"
    assert c.pivot_on == ("host",) and c.window == "1h"
    assert c.rule_id == "enrichment:seed:all-sysmon-on-host"
    assert enrichment_candidates([rule("no-block")]) == []


def test_expensive_rules_are_dropped_unless_allowed_and_results_are_capped():
    seed = rule("seed", story=["S"])
    members = [rule(f"r{i}", name=f"R{i:02d}", story=["S"]) for i in range(30)]
    members[0] = rule("r0", name="R00", story=["S"], expensive=True)
    picked = select_followups([seed], corpus(seed, *members), SelectionPolicy(max_followups=5))
    assert len(picked) == 5
    assert "r0" not in {c.rule_id for c in picked}  # expensive dropped
    assert select_followups([seed], corpus(seed, *members), SelectionPolicy(include_expensive=True, max_followups=100))


# --- pivot / scoping


def test_scope_matches_a_value_across_every_source_field_and_ands_the_types():
    clause = scope_clause({EntityType.HOST: ["ws-01"], EntityType.USER: ["jdoe"]})
    assert " AND " in clause
    assert 'agent_name:"ws-01"' in clause
    assert 'data_win_system_computer:"ws-01"' in clause  # Sysmon's field for the same host
    assert 'sophos_endpoint_name:"ws-01"' in clause  # Sophos's field
    assert 'data_win_eventdata_user:"jdoe"' in clause
    assert 'data_office365_UserId:"jdoe"' in clause


def test_scope_is_empty_when_nothing_pivotable_is_present():
    assert scope_clause({EntityType.PROCESS: ["guid"]}) == ""  # a process guid is not a pivot
    assert scope_clause({}) == ""


def test_followup_query_confines_the_rule_to_the_scope():
    assert followup_query('data_win_system_eventID:"11"', 'agent_name:"ws-01"') == '(data_win_system_eventID:"11") AND (agent_name:"ws-01")'
    assert followup_query("*", 'agent_name:"ws-01"') == 'agent_name:"ws-01"'  # a match-all rule becomes just the scope
    assert followup_query("rule_id:5503", "") == "rule_id:5503"  # no scope, no change


def test_lucene_values_are_escaped():
    clause = scope_clause({EntityType.USER: ["corp\\jdoe"]})
    assert "corp\\\\jdoe" in clause  # the backslash is escaped
    # inside a quoted phrase only backslash and double-quote are escaped; a hyphen stays literal
    assert escape_lucene('a"b') == 'a\\"b'
    assert escape_lucene("a\\b") == "a\\\\b"
    assert escape_lucene("ws-01") == "ws-01"


def test_the_window_pads_the_incident_and_formats_the_range_explicitly():
    start, end = datetime(2026, 10, 1, 10, 0, 0), datetime(2026, 10, 1, 10, 30, 0)
    window = pivot_window(start, end, PivotPolicy(window=timedelta(hours=1)))
    assert window.start == datetime(2026, 10, 1, 9, 0, 0)
    assert window.end == datetime(2026, 10, 1, 11, 30, 0)
    rng = window.as_range()["range"]["timestamp"]
    assert rng["gte"] == "2026-10-01 09:00:00.000" and rng["format"] == "yyyy-MM-dd HH:mm:ss.SSS"
