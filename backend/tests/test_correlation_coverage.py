"""Corpus coverage analyzer over the correlation blocks (pure, no I/O)."""

import json

from app.correlation.domain.coverage import corpus_coverage
from app.correlation.domain.coverage import coverage_dict
from app.correlation.domain.followup import CorpusRule


def _rule(rid, correlation=None, expensive=False):
    return CorpusRule(rid, rid.upper(), "data_win_system_eventID:1", correlation=correlation, expensive=expensive)


def _corpus(*rules):
    return {r.id: r for r in rules}


def test_coverage_counts_related_enrichment_both_and_neither():
    corpus = _corpus(
        _rule(
            "r1",
            correlation={
                "related_rules": [{"id": "a"}, {"id": "b"}],
                "enrichment_searches": [{"name": "s", "query": "q", "pivot_on": ["host"], "window": "2h"}],
            },
        ),
        _rule(
            "r2",
            correlation={
                "enrichment_searches": [
                    {"name": "u", "query": "q", "pivot_on": ["user"]},
                    {"name": "hi", "query": "q", "pivot_on": ["host", "ip"], "window": "1h"},
                ],
            },
        ),
        _rule("r3", correlation={"related_rules": [{"id": "x"}]}),
        _rule("r4", correlation=None, expensive=True),
    )
    report = corpus_coverage(corpus)
    assert report.total_rules == 4
    assert report.with_related_rules == 2  # r1, r3
    assert report.with_enrichment_searches == 2  # r1, r2
    assert report.with_both == 1  # r1
    assert report.with_neither == 1  # r4
    assert report.total_related_rules == 3  # 2 + 1
    assert report.total_enrichment_searches == 3  # 1 + 2
    assert report.expensive_rules == 1


def test_coverage_distributes_pivots_and_windows():
    corpus = _corpus(
        _rule("r1", correlation={"enrichment_searches": [{"name": "s", "query": "q", "pivot_on": ["host"], "window": "2h"}]}),
        _rule(
            "r2",
            correlation={
                "enrichment_searches": [
                    {"name": "u", "query": "q", "pivot_on": ["user"]},
                    {"name": "hi", "query": "q", "pivot_on": ["host", "ip"], "window": "1h"},
                ],
            },
        ),
    )
    report = corpus_coverage(corpus)
    assert report.pivot_counts == {"host": 2, "ip": 1, "user": 1}
    assert report.window_counts == {"(default)": 1, "1h": 1, "2h": 1}


def test_enrichment_with_no_pivot_is_counted_as_none():
    corpus = _corpus(_rule("r1", correlation={"enrichment_searches": [{"name": "s", "query": "q"}]}))
    report = corpus_coverage(corpus)
    assert report.pivot_counts == {"(none)": 1}
    assert report.window_counts == {"(default)": 1}


def test_coverage_dict_is_json_safe():
    corpus = _corpus(_rule("r1", correlation={"enrichment_searches": [{"name": "s", "query": "q", "pivot_on": ["host"]}]}))
    data = coverage_dict(corpus_coverage(corpus))
    assert json.loads(json.dumps(data)) == data
    assert data["total_rules"] == 1 and data["pivot_counts"] == {"host": 1}


def test_empty_corpus():
    report = corpus_coverage({})
    assert report.total_rules == 0 and report.with_neither == 0
    assert report.pivot_counts == {} and report.window_counts == {}
