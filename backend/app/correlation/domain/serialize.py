"""Turning correlated incidents into plain, JSON-safe records — pure, no I/O.

The engine's objects (``Incident``, ``RepeatGroup``, ``Link``, ``IncidentScore``) are rich
dataclasses carrying the live alerts. Persistence (``services.persistence``) and any API
surface need a flat, stable projection instead: enums as their values, datetimes as ISO
strings, and only the fields a stored incident is read back by — never the whole alert
documents. Keeping this pure (domain, no store) means the same record shape is what a test
asserts, what MinIO holds, and what a route would return.

``SCHEMA_VERSION`` is bumped when the record shape changes meaningfully, so a reader can tell
an old stored record from a new one (the store treats a mismatch as a miss), exactly like
File Analysis's ``ENGINE_VERSION``.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from app.correlation.domain.entities import EntityType
from app.correlation.domain.fingerprint import incident_fingerprint
from app.correlation.domain.groups import RepeatGroup
from app.correlation.domain.linking import Incident
from app.correlation.domain.linking import Link
from app.correlation.domain.pivot import ENTITY_FIELDS
from app.correlation.domain.pivot import escape_lucene
from app.correlation.domain.scoring import IncidentScore

#: Bump when the incident/group/link/score record shape changes (see module docstring).
#:   1: initial — incident + groups + links + score + copilot_alert_ids
#:   2: + fingerprint (stable cross-run incident identity)
SCHEMA_VERSION = 2


def _iso(value: datetime) -> str:
    """A naive-UTC datetime to ``YYYY-MM-DDTHH:MM:SS`` — the engine's times are naive UTC."""
    return value.replace(microsecond=0).isoformat()


def _sorted_strs(values) -> List[str]:
    return sorted(str(v) for v in values)


_MAX_EVENT_VALUE = 4000


def _clip_event(value: Any) -> Any:
    """JSON-safe and length-bounded, like the follow-up hunt's samples: nested structures are
    stringified and long strings truncated, so one raw log can't bloat the stored incident."""
    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, str) and len(value) > _MAX_EVENT_VALUE:
        return value[:_MAX_EVENT_VALUE] + "…"
    return value


def _sample_event(group: RepeatGroup) -> Optional[Dict[str, Any]]:
    """One representative raw log for the detection: the most recent occurrence's original event,
    flattened and value-clipped.

    The incident deliberately doesn't keep every alert document (see ``group_record``), but one
    real log per detection lets an analyst see *what fired* without leaving the tab. The full set
    lives on the CoPilot alerts the node links to (``copilot_alert_ids``); ``_copilot_alert_id``
    names the alert this particular log came from so the UI can link straight to it.
    """
    if not group.alerts:
        return None
    latest = group.alerts[-1]  # alerts are kept in seen_at order, so the last is the most recent
    event = getattr(latest.facts, "event", None) or {}
    doc: Dict[str, Any] = {k: _clip_event(v) for k, v in event.items()}
    if not doc:
        return None
    if latest.facts.copilot_alert_id is not None:
        doc["_copilot_alert_id"] = latest.facts.copilot_alert_id
    return doc


def _copilot_alert_ids(group: RepeatGroup) -> List[int]:
    """The CoPilot alert ids this group covers, de-duplicated, first-seen order.

    This is the link back to the real alerts an incident is built from: ingest merges
    repeats into one open alert, so several occurrences can share one id.
    """
    ids: List[int] = []
    seen = set()
    for alert in group.alerts:
        cid = alert.facts.copilot_alert_id
        if cid is not None and cid not in seen:
            seen.add(cid)
            ids.append(cid)
    return ids


def group_record(group: RepeatGroup) -> Dict[str, Any]:
    """One repeat group, flattened — never the alert documents, only what identifies it."""
    detection = group.detection
    return {
        "id": group.id,
        "subject": group.subject,
        "subject_via": group.subject_via,
        "detection": {
            "key": detection.key,
            "title": detection.title,
            "rule": detection.rule,
            "search": detection.search,
        },
        "actor": group.actor,
        "alert_count": len(group.alerts),
        "first_seen": _iso(group.first_seen),
        "last_seen": _iso(group.last_seen),
        "severity": group.severity,
        "families": _sorted_strs(f.value for f in group.families),
        "tactics": _sorted_strs(group.tactics),
        "techniques": _sorted_strs(group.techniques),
        "seeds": _sorted_strs(s.value for s in group.seeds),
        "copilot_alert_ids": _copilot_alert_ids(group),
        "sample_event": _sample_event(group),
    }


def link_record(link: Link) -> Dict[str, Any]:
    return {
        "a": link.a,
        "b": link.b,
        "type": link.type.value,
        "key": link.key,
        "at": _iso(link.at),
        "strength": int(link.strength),
    }


def score_record(score: IncidentScore) -> Dict[str, Any]:
    return {
        "score": score.score,
        "band": score.band.value,
        "factors": [{"name": f.name, "points": f.points, "detail": f.detail} for f in score.factors],
    }


def incident_copilot_alert_ids(incident: Incident) -> List[int]:
    """Every CoPilot alert id across the incident's groups, de-duplicated, ascending."""
    ids = {cid for group in incident.groups for cid in _copilot_alert_ids(group)}
    return sorted(ids)


# The entity types the UI offers as launchpad pivots, in the order they read on an incident.
_PIVOT_TYPES = ((EntityType.HOST, "host"), (EntityType.USER, "user"), (EntityType.IP, "ip"))


def incident_pivots(incident: Incident) -> List[Dict[str, str]]:
    """Host/user/IP pivots for the incident: each a ``{type, value, query}`` the UI turns into a
    jump to Event Search scoped to that entity.

    ``query`` matches the value across every field a source could hold it in (``ENTITY_FIELDS`` —
    the same lists the follow-up hunt scopes by), so the pivot finds the host/user/address whatever
    the source names it, not just one field. Values are the normalized ones the engine fused on
    (lowercased host/user), which the indices' analyzed fields still match case-insensitively.
    """
    out: List[Dict[str, str]] = []
    for entity_type, label in _PIVOT_TYPES:
        fields = ENTITY_FIELDS.get(entity_type, ())
        if not fields:
            continue
        values = {v for group in incident.groups for v in group.values(entity_type)}
        if entity_type is EntityType.HOST:
            # a host named only in the subject (resolved by name, not seen in a field) still pivots
            values |= {g.subject.split(":", 1)[1] for g in incident.groups if g.subject.startswith("host:")}
        for value in sorted(v for v in values if v):
            clause = "(" + " OR ".join(f'{field}:"{escape_lucene(value)}"' for field in fields) + ")"
            out.append({"type": label, "value": value, "query": clause})
    return out


def incident_record(
    incident: Incident,
    score: Optional[IncidentScore] = None,
    *,
    run_id: Optional[str] = None,
    followup: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """The full, JSON-safe record for one incident.

    ``followup`` is a follow-up-run record (``services.persistence.followup_run_record``)
    embedded when the hunt around this incident has been run; ``None`` otherwise.
    """
    record: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "incident_id": incident.id,
        "fingerprint": incident_fingerprint(incident),
        "customer_code": incident.customer_code,
        "first_seen": _iso(incident.first_seen),
        "last_seen": _iso(incident.last_seen),
        "alert_count": incident.alert_count,
        "group_count": len(incident.groups),
        "subjects": _sorted_strs(incident.subjects),
        "detections": _sorted_strs(incident.detections),
        "tactics": _sorted_strs(incident.tactics),
        "families": _sorted_strs(f.value for f in incident.families),
        "copilot_alert_ids": incident_copilot_alert_ids(incident),
        "pivots": incident_pivots(incident),
        "groups": [group_record(g) for g in incident.groups],
        "links": [link_record(link) for link in incident.links],
        "score": score_record(score) if score is not None else None,
        "followup": followup,
    }
    return record


def incident_summary(record: Dict[str, Any]) -> Dict[str, Any]:
    """A light index row for listing — never the groups, links or follow-up hits.

    Takes the full ``incident_record`` output so the store writes one small object per
    incident alongside the full one, like File Analysis's ``summary.json``.
    """
    score = record.get("score") or {}
    followup = record.get("followup") or {}
    return {
        "schema_version": record.get("schema_version"),
        "run_id": record.get("run_id"),
        "incident_id": record.get("incident_id"),
        "fingerprint": record.get("fingerprint"),
        "customer_code": record.get("customer_code"),
        "first_seen": record.get("first_seen"),
        "last_seen": record.get("last_seen"),
        "alert_count": record.get("alert_count"),
        "group_count": record.get("group_count"),
        "subjects": record.get("subjects", []),
        "detections": record.get("detections", []),
        "tactics": record.get("tactics", []),
        "score": score.get("score"),
        "band": score.get("band"),
        "copilot_alert_ids": record.get("copilot_alert_ids", []),
        "followup_hits": followup.get("with_hits"),
    }
