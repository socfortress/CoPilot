"""A stable identity for an incident across correlation runs — pure, no I/O.

An incident's ``id`` is only its position within one ``correlate()`` batch (0, 1, 2…), so the
same incident seen by two ticks, or by a replay and a tick, gets different ids. For continuity —
"this is the incident we saw last tick, still open" — it needs an identity derived from *what it
is*, not *when it was numbered*: its customer, the assets it touches, the detections that fired,
and the actors behind them. Times, alert ids and counts are deliberately left out, because those
shift tick to tick while the incident is the same one.

This is the SIEM "episode"/"notable-event dedup key" an enterprise console keys continuity on.
It is shape-based: if the incident grows (a new detection or asset joins as the attack
progresses) the fingerprint changes, which is the right signal that the incident is no longer the
same shape. Deterministic: stable sorts throughout, so the same shape always hashes the same.
"""

from __future__ import annotations

import hashlib
from typing import List

from app.correlation.domain.linking import Incident

_SEP = "\x1f"  # unit separator — cannot occur in a host/user/detection value


def _actors(incident: Incident) -> List[str]:
    return sorted({g.actor for g in incident.groups if g.actor})


def incident_fingerprint(incident: Incident, *, include_actors: bool = True) -> str:
    """A deterministic ``corr-<16 hex>`` key for the incident's shape.

    Keyed on customer + sorted subjects + sorted detections (+ sorted actors by default). Two
    incidents with the same shape in different runs get the same fingerprint; a different asset,
    detection or actor changes it.
    """
    parts = [
        incident.customer_code,
        "|".join(sorted(incident.subjects)),
        "|".join(sorted(incident.detections)),
    ]
    if include_actors:
        parts.append("|".join(_actors(incident)))
    digest = hashlib.sha256(_SEP.join(parts).encode("utf-8")).hexdigest()[:16]
    return f"corr-{digest}"
