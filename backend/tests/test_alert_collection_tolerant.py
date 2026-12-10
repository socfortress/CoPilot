"""The gl-events collector must not let one un-collectable event (an aggregation event, which has
no per-message ``origin_context``) discard every alert in the index.

Before the fix, ``fetch_alerts_batch`` / ``fetch_alerts_for_index`` built the whole batch in one
list comprehension; a single ``AlertPayloadItem`` validation error raised, the caller's ``except``
returned ``[], 0``, and an index holding even one aggregation event collected nothing. This pins
the per-hit tolerance: valid (filter) alerts beside an aggregation event are still collected.

Run explicitly:  ../.venv/Scripts/python.exe -m pytest tests/test_alert_collection_tolerant.py -q
"""
from app.incidents.services.alert_collection import _parse_hits_tolerant


def _source(with_origin_context: bool = True) -> dict:
    s = {
        "id": "ev-1",
        "event_definition_type": "aggregation-v1",
        "event_definition_id": "def-1",
        "timestamp": "2026-11-05T12:00:00.000Z",
        "timestamp_processing": "2026-11-05T12:00:00.000Z",
        "streams": ["s1"],
        "source_streams": ["s1"],
        "message": "m",
        "source": "host-a",
        "key_tuple": [],
        "key": "k",
        "priority": 2,
        "alert": True,
        "fields": {"COPILOT_ALERT_ID": "NONE"},
    }
    if with_origin_context:  # a filter event references the exact source message
        s["origin_context"] = "urn:graylog:message:es:wazuh_1:abcdef_123"
    return s


def _hit(_id: str, with_origin_context: bool) -> dict:
    return {"_index": "gl-events_1", "_id": _id, "_source": _source(with_origin_context)}


def test_aggregation_event_does_not_drop_the_batch():
    hits = [_hit("a1", True), _hit("a2", False), _hit("a3", True)]  # middle one is an aggregation event
    items = _parse_hits_tolerant(hits, "gl-events_1")
    assert len(items) == 2
    assert {i.id for i in items} == {"a1", "a3"}


def test_all_valid_hits_are_kept():
    items = _parse_hits_tolerant([_hit("a1", True), _hit("a2", True)], "gl-events_1")
    assert len(items) == 2


def test_all_un_collectable_returns_empty_without_raising():
    # an index of only aggregation events collects nothing, but must not raise (which would have
    # discarded sibling indices' batches in the caller).
    items = _parse_hits_tolerant([_hit("a1", False), _hit("a2", False)], "gl-events_1")
    assert items == []
