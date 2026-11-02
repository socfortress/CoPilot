"""Reading the alerts CoPilot has already created, as engine input.

The engine runs downstream of alert creation: it reads the ``gl-events`` documents the
collector has stamped with a numeric ``COPILOT_ALERT_ID``, fetches each one's original log
(the ``origin_context`` points at it), and builds ``AlertFacts``. It never creates or
changes an alert.

Why read the Graylog events rather than CoPilot's ``incident_management_alert`` rows: the
Graylog event carries ``RULE_ID`` (which CoPilot Search fired) and points at the full
original log (every entity the domain reads), while the stored alert keeps only the fields
the source's ingest dictionary listed and merges occurrences under one title. Reading the
events keeps each occurrence and its search identity, and ``COPILOT_ALERT_ID`` still tells us
which ones CoPilot merged into one alert.

Originals age out (about 41% within retention on production), so an event whose original is
gone still yields facts from the thin Graylog fields -- the engine simply resolves fewer
entities for it.
"""

from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List
from typing import Mapping
from typing import Optional
from typing import Sequence
from typing import Tuple

from loguru import logger

from app.correlation.domain.entities import AlertFacts
from app.correlation.services.ingest import build_alert_facts
from app.correlation.services.ingest import copilot_alert_id

Ref = Tuple[str, str]  # (index, document id)

# A processed alert carries a numeric COPILOT_ALERT_ID; NONE and the SKIPPED_* markers do not.
_PROCESSED = {"bool": {"must": [{"exists": {"field": "fields.COPILOT_ALERT_ID"}}],
                       "must_not": [{"prefix": {"fields.COPILOT_ALERT_ID": "NONE"}},
                                    {"prefix": {"fields.COPILOT_ALERT_ID": "SKIPPED"}}]}}


def parse_origin_context(origin_context: Optional[str]) -> Optional[Ref]:
    """``urn:graylog:message:es:<index>:<id>`` -> ``(index, id)``; None for any other shape."""
    parts = (origin_context or "").split(":")
    return (parts[4], parts[5]) if len(parts) == 6 and parts[4] and parts[5] else None


async def _fetch_originals(es, refs: Sequence[Ref], batch: int = 500) -> Dict[Ref, Mapping[str, Any]]:
    originals: Dict[Ref, Mapping[str, Any]] = {}
    unique = list(dict.fromkeys(refs))
    for start in range(0, len(unique), batch):
        docs = [{"_index": index, "_id": doc_id} for index, doc_id in unique[start : start + batch]]
        try:
            result = await es.mget(body={"docs": docs}, request_timeout=120)
        except Exception as exc:  # a missing index must not lose the rest
            logger.warning(f"correlation: mget of {len(docs)} originals failed: {exc}")
            continue
        for doc in result["docs"]:
            if doc.get("found"):
                originals[(doc["_index"], doc["_id"])] = doc["_source"]
    return originals


async def collect_alert_facts(
    es,
    indices: Sequence[str],
    *,
    gte: Optional[str] = None,
    customer_codes: Optional[Sequence[str]] = None,
    max_events: int = 20000,
) -> List[AlertFacts]:
    """Build ``AlertFacts`` for the processed Graylog events in ``indices``.

    ``gte`` bounds the window (an indexer date-math string such as ``now-7d`` or an explicit
    timestamp); ``customer_codes`` narrows to those tenants. Events are read newest-first and
    capped at ``max_events``.
    """
    must: List[dict] = [_PROCESSED]
    if gte:
        must.append({"range": {"timestamp": {"gte": gte}}})
    if customer_codes:
        must.append({"terms": {"fields.CUSTOMER_CODE": list(customer_codes)}})
    query = {"query": {"bool": {"must": must}}, "sort": [{"timestamp": {"order": "desc"}}]}

    events: List[Tuple[str, Mapping[str, Any]]] = []
    result = await es.search(index=list(indices), body=query, size=min(2000, max_events), scroll="2m",
                             request_timeout=120, ignore_unavailable=True, allow_no_indices=True)
    scroll_id = result.get("_scroll_id")
    try:
        while result["hits"]["hits"] and len(events) < max_events:
            events.extend((hit["_id"], hit["_source"]) for hit in result["hits"]["hits"])
            result = await es.scroll(scroll_id=scroll_id, scroll="2m", request_timeout=120)
            scroll_id = result.get("_scroll_id")
    finally:
        if scroll_id:
            try:
                await es.clear_scroll(scroll_id=scroll_id)
            except Exception:
                pass
    events = events[:max_events]

    refs = {event_id: parse_origin_context(source.get("origin_context")) for event_id, source in events}
    originals = await _fetch_originals(es, [ref for ref in refs.values() if ref])

    facts = []
    for event_id, source in events:
        ref = refs[event_id]
        facts.append(build_alert_facts(source, originals.get(ref) if ref else None, event_id=event_id,
                                       index_name=ref[0] if ref else None))
    logger.info(f"correlation: collected {len(facts)} alert facts ({sum(1 for e, s in events if copilot_alert_id(s.get('fields') or {}))} processed) "
                f"from {len(indices)} index pattern(s); {sum(1 for r in refs.values() if r and r in originals)} originals still retained")
    return facts
