"""Running the related CoPilot Searches around an incident and collecting what they find.

This is the project's core: when an incident forms from a CoPilot Search alert, pick the
related searches (``domain.followup``), scope each to the incident's host/user/IP within a
window (``domain.pivot``), run them against the alert indices, and return the hits. The
engine never writes an alert; this only reads.

The rule corpus and the MITRE matrix are CoPilot Searches' own in-memory caches; tactics are
resolved through the detection-catalog service (the auth-scope sidestep pattern -- call the
service, don't widen a route). Each pivot has its own timeout and fails open, because a slow
or malformed one must not sink the rest of the hunt.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from dataclasses import field
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import List
from typing import Mapping
from typing import Optional
from typing import Sequence

from loguru import logger

from app.correlation.domain.entities import EntityType
from app.correlation.domain.followup import CorpusRule
from app.correlation.domain.followup import FollowupCandidate
from app.correlation.domain.followup import SelectionPolicy
from app.correlation.domain.followup import canonical_tactic
from app.correlation.domain.followup import enrichment_candidates
from app.correlation.domain.followup import select_followups
from app.correlation.domain.linking import Incident
from app.correlation.domain.pivot import PivotPolicy
from app.correlation.domain.pivot import followup_query
from app.correlation.domain.pivot import pivot_window
from app.correlation.domain.pivot import scope_clause

#: Enrichment ``pivot_on`` names -> the entity type to scope by.
_PIVOT_NAMES = {
    "host": EntityType.HOST,
    "ip": EntityType.IP,
    "user": EntityType.USER,
    "mac": EntityType.MAC,
    "hash": EntityType.HASH,
    "domain": EntityType.DOMAIN,
}


def _parse_duration(value: str) -> int:
    """``"1h"``/``"30m"``/``"45s"``/``"2d"``/``"300"`` -> seconds; 0 when unparseable."""
    match = re.fullmatch(r"\s*(\d+)\s*([smhd]?)\s*", str(value or ""))
    if not match:
        return 0
    return int(match.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[match.group(2)]


#: The alert indices a follow-up searches: everything but the system/internal indices. The
#: same wildcard+exclusion pattern CoPilot Searches' firing-stats cache uses (one short
#: string ES resolves server-side -- never a long index list, which overflows the HTTP line).
ALERT_INDEX_PATTERN = (
    "*,-.*,-_*,-gl-events*,-wazuh-monitoring-*,-wazuh-statistics-*,-wazuh-states-*,-wazuh-vulnerabilities-*,-security-auditlog-*"
)

#: A sample hit keeps its whole matched document now (flattened, each value length-bounded), so a
#: follow-up hunt's hits are inspectable as real logs rather than a handful of fields. Bounded by
#: ``sample_size`` (a few per search); the UI picks its own headline fields to lead with.
_MAX_SAMPLE_VALUE = 4000


def _clip(value: Any) -> Any:
    """JSON-safe and length-bounded: nested structures are stringified, long strings truncated,
    so one pathological field (a base64 blob, a stack trace) can't bloat the stored run."""
    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, str) and len(value) > _MAX_SAMPLE_VALUE:
        return value[:_MAX_SAMPLE_VALUE] + "…"
    return value


def _list(value) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value if v is not None]


def is_expensive_query(query: str) -> bool:
    """A query that scans ``full_log`` -- those regex rules measured ~20s per 30-day pivot."""
    return "full_log" in (query or "").lower()


def build_corpus_rule(rule: Mapping[str, Any], tactics_resolver=None) -> Optional[CorpusRule]:
    """A CoPilot Searches rule dict -> ``CorpusRule``; None when it has no Graylog query to run."""
    graylog = rule.get("graylog")
    query = graylog.get("query", "") if isinstance(graylog, dict) else ""
    if not query:
        return None
    tags = rule.get("tags") or {}
    mitre_ids = _list(tags.get("mitre_attack_id"))
    tactics = tactics_resolver(mitre_ids) if tactics_resolver else _list(tags.get("tactics"))
    canonical = frozenset(c for c in (canonical_tactic(t) for t in tactics) if c)
    correlation = rule.get("correlation") if isinstance(rule.get("correlation"), Mapping) else None
    return CorpusRule(
        id=str(rule.get("id", "")),
        name=str(rule.get("name", rule.get("id", ""))),
        graylog_query=query,
        analytic_story=tuple(_list(tags.get("analytic_story"))),
        tactics=canonical,
        data_source=tuple(_list(rule.get("data_source"))),
        product=tuple(_list(tags.get("product"))),
        correlation=correlation,
        expensive=is_expensive_query(query),
    )


def build_corpus(rules: Sequence[Mapping[str, Any]], tactics_resolver=None) -> Dict[str, CorpusRule]:
    corpus: Dict[str, CorpusRule] = {}
    for rule in rules:
        built = build_corpus_rule(rule, tactics_resolver)
        if built and built.id:
            corpus[built.id] = built
    return corpus


def incident_pivot_values(incident: Incident) -> Dict[EntityType, set]:
    """The entity values to scope a follow-up by: the host/user/IP/… observed in the incident.

    Normalized values (lowercased host/user) are used deliberately: the indices' analyzed
    fields match them case-insensitively, so ``agent_name:"ws-01"`` still finds ``WS-01``.
    """
    values: Dict[EntityType, set] = {}
    for entity_type in (EntityType.HOST, EntityType.IP, EntityType.USER, EntityType.MAC, EntityType.HASH, EntityType.DOMAIN):
        found = {v for group in incident.groups for v in group.values(entity_type)}
        # a host subject resolved by name (not in any field) still deserves a host pivot
        if entity_type is EntityType.HOST:
            found |= {g.subject.split(":", 1)[1] for g in incident.groups if g.subject.startswith("host:")}
        if found:
            values[entity_type] = found
    return values


def seed_rules(incident: Incident, corpus: Mapping[str, CorpusRule]) -> List[CorpusRule]:
    """The corpus rules whose CoPilot Search fired in this incident."""
    ids = {g.detection.search for g in incident.groups if g.detection.search}
    return [corpus[i] for i in ids if i in corpus]


@dataclass(frozen=True)
class FollowupResult:
    candidate: FollowupCandidate
    query: str
    hits: int
    samples: List[dict] = field(default_factory=list)
    error: Optional[str] = None


@dataclass(frozen=True)
class FollowupRun:
    incident_id: int
    customer_code: str
    scope: str
    seeds: List[str]
    results: List[FollowupResult]

    @property
    def with_hits(self) -> List[FollowupResult]:
        return [r for r in self.results if r.hits > 0]


def _summarize(hit: Mapping[str, Any]) -> dict:
    """The full matched document (flattened, values clipped) plus its index and id, so the hunt's
    hits are the real logs an analyst can inspect, not a curated projection of them."""
    source = hit.get("_source", {}) or {}
    doc = {k: _clip(v) for k, v in source.items()}
    doc["_index"] = hit.get("_index")
    doc["_id"] = hit.get("_id")
    return doc


async def run_followups(
    es,
    incident: Incident,
    corpus: Mapping[str, CorpusRule],
    *,
    indices: str = ALERT_INDEX_PATTERN,
    selection: SelectionPolicy = SelectionPolicy(),
    pivot: PivotPolicy = PivotPolicy(),
    sample_size: int = 3,
    per_pivot_timeout: int = 20,
) -> FollowupRun:
    """Run the related searches around ``incident`` and return their hits (read-only)."""
    seeds = seed_rules(incident, corpus)
    values = incident_pivot_values(incident)
    scope = scope_clause(values, pivot)
    run = FollowupRun(incident.id, incident.customer_code, scope, [s.id for s in seeds], [])
    if not seeds or not scope:
        # nothing fired by a CoPilot Search, or no entity to pivot on -- never run fleet-wide
        return run

    # related existing searches + the ad-hoc enrichment searches authored on the fired rules
    candidates = select_followups(seeds, corpus, selection) + enrichment_candidates(seeds)
    window = pivot_window(incident.first_seen, incident.last_seen, pivot)

    def scope_and_window(candidate: FollowupCandidate):
        """A candidate's scope and window -- the incident defaults, unless an enrichment search overrides."""
        if candidate.source != "enrichment":
            return scope, window
        cand_scope = scope
        if candidate.pivot_on:
            types = tuple(_PIVOT_NAMES[p] for p in candidate.pivot_on if p in _PIVOT_NAMES)
            if types:
                cand_scope = scope_clause(
                    values,
                    PivotPolicy(pivot_types=types, window=pivot.window, max_values_per_type=pivot.max_values_per_type),
                )
        cand_window = window
        if candidate.window and (secs := _parse_duration(candidate.window)):
            cand_window = pivot_window(incident.first_seen, incident.last_seen, PivotPolicy(window=timedelta(seconds=secs)))
        return cand_scope, cand_window

    async def run_one(candidate: FollowupCandidate) -> FollowupResult:
        cand_scope, cand_window = scope_and_window(candidate)
        if not cand_scope:
            # an enrichment search pivots on entities this incident doesn't have -- skip, don't run fleet-wide
            return FollowupResult(candidate, candidate.graylog_query, 0, error="no entity to scope this enrichment search")
        query = followup_query(candidate.graylog_query, cand_scope)
        body = {
            "size": sample_size,
            "track_total_hits": True,
            "sort": [{"timestamp": {"order": "desc", "unmapped_type": "date"}}],
            "query": {"bool": {"must": [{"query_string": {"query": query, "lenient": True}}], "filter": [cand_window.as_range()]}},
        }
        try:
            resp = await asyncio.wait_for(
                es.search(index=indices, body=body, request_timeout=per_pivot_timeout, ignore_unavailable=True, allow_no_indices=True),
                timeout=per_pivot_timeout + 5,
            )
            total = resp["hits"]["total"]
            hits = total["value"] if isinstance(total, dict) else total
            return FollowupResult(candidate, query, hits, [_summarize(h) for h in resp["hits"]["hits"]])
        except Exception as exc:  # fail open: one bad pivot must not sink the hunt
            logger.warning(f"correlation follow-up {candidate.rule_id} failed: {type(exc).__name__}: {exc}")
            return FollowupResult(candidate, query, 0, error=f"{type(exc).__name__}: {exc}")

    results = await asyncio.gather(*(run_one(c) for c in candidates))
    return FollowupRun(incident.id, incident.customer_code, scope, [s.id for s in seeds], list(results))
