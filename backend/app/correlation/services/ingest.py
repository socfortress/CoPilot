"""From a processed Graylog event to the engine's ``AlertFacts``.

Every CoPilot Search fires through a Graylog event definition that stamps five fields on each
event: ``ALERT_ID`` (the source document's id), ``ALERT_SOURCE``, ``CUSTOMER_CODE``,
``RULE_ID`` (the CoPilot Search's own id) and ``COPILOT_ALERT_ID`` (the CoPilot alert it
became, or ``NONE``/``SKIPPED_*`` before the collector processed it). The collector then
fetches the *original* log the event points at (via ``origin_context``) and creates the
alert from it.

The engine wants both: the original log carries the entities (``agent_name``,
``data_win_*``, …) the domain reads, while the Graylog wrapper carries the two things the
original does not -- *which search fired* (``RULE_ID``) and *which CoPilot alert this became*
(``COPILOT_ALERT_ID``), so repeated occurrences that CoPilot merged into one open alert are
recognised as one. ``build_alert_facts`` joins the two; fetching them is the caller's job
(``collect`` will add it against the indexer), which keeps this adapter pure and testable.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from typing import Mapping
from typing import Optional

from app.correlation.domain.entities import AlertFacts

#: The collector's sentinel and the markers we set on events it can never create an alert
#: from. An event still carrying any of these did not become a CoPilot alert.
_NOT_AN_ALERT = frozenset({"NONE", "", "SKIPPED_AGGREGATION"})

_TIME_FORMATS = ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S")


def parse_timestamp(value: Any) -> Optional[datetime]:
    """A Graylog/indexer timestamp to a naive UTC ``datetime``, or None.

    Accepts epoch milliseconds and the ISO-ish strings the indexer stores, with or without a
    trailing ``Z`` or a fractional part. The zone marker is dropped rather than parsed: these
    timestamps are already UTC, and the engine compares them to each other.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return datetime.utcfromtimestamp(value / 1000 if value > 1e11 else value)
    text = str(value).strip().replace("Z", "").replace("T", " ")
    text = text.split("+")[0].strip()[:26]
    for fmt in (f.replace("T", " ") for f in _TIME_FORMATS):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def copilot_alert_id(graylog_fields: Mapping[str, Any]) -> Optional[int]:
    """The CoPilot alert id stamped on the event, or None when it is not (yet) an alert."""
    raw = str(graylog_fields.get("COPILOT_ALERT_ID", "")).strip()
    return int(raw) if raw.isdigit() else None


def build_alert_facts(
    graylog_source: Mapping[str, Any],
    original_source: Optional[Mapping[str, Any]],
    *,
    event_id: str,
    index_name: Optional[str] = None,
) -> AlertFacts:
    """Join a Graylog event and its original log into one ``AlertFacts``.

    ``graylog_source`` is a ``gl-events`` document's ``_source``; ``original_source`` is the
    log it points at, when still retained (41% of them age out, so it may be None -- then the
    engine reads the thin Graylog fields alone). ``event_id`` is the Graylog document's ``_id``,
    used as the per-occurrence id so two occurrences never collide.
    """
    fields = graylog_source.get("fields") or {}
    event = dict(original_source) if original_source else dict(graylog_source)

    customer = fields.get("CUSTOMER_CODE") or (original_source or {}).get("agent_labels_customer") or "unknown"
    seen_at = (
        parse_timestamp((original_source or {}).get("timestamp")) or parse_timestamp(graylog_source.get("timestamp")) or datetime.utcnow()
    )
    # agent 000 is the manager collecting on another system's behalf, so its name is not the asset.
    agent_name = (original_source or {}).get("agent_name")
    asset = agent_name if agent_name and str((original_source or {}).get("agent_id")) != "000" else None

    return AlertFacts(
        alert_id=event_id,
        customer_code=str(customer),
        title=str(graylog_source.get("message") or fields.get("ALERT_SOURCE") or "Alert"),
        seen_at=seen_at,
        event=event,
        source=(original_source or {}).get("syslog_type") or fields.get("ALERT_SOURCE"),
        index_name=index_name or (original_source or {}).get("_index"),
        asset_name=asset,
        search_id=(str(fields["RULE_ID"]).strip() if fields.get("RULE_ID") else None),
        copilot_alert_id=copilot_alert_id(fields),
    )


def is_processed_alert(graylog_source: Mapping[str, Any]) -> bool:
    """Whether this Graylog event became a CoPilot alert (has a numeric ``COPILOT_ALERT_ID``)."""
    return copilot_alert_id(graylog_source.get("fields") or {}) is not None
