"""Response shapes for the correlation read API.

The store already holds flat, JSON-safe records (``domain.serialize``), so these models are a
thin, documented contract over them, not a second projection: the list endpoints validate the
small run-manifest and incident-summary rows; the full incident record is returned as-is (it is
already a projection, and re-declaring every nested group/link/factor field would only drift
from ``serialize.py``). ``extra="ignore"`` keeps a reader tolerant of a newer stored record.
"""

from __future__ import annotations

from typing import Dict
from typing import List
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict


class RunManifestOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    schema_version: int
    run_id: str
    customer_code: str
    created_at: str
    incident_count: int
    incident_ids: List[int]
    #: The CoPilot alerts the run's incidents hold (runs stored before the alert index have none).
    alert_count: Optional[int] = None
    alert_id_min: Optional[int] = None
    alert_id_max: Optional[int] = None


class IncidentSummaryOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    schema_version: Optional[int] = None
    run_id: Optional[str] = None
    incident_id: int
    fingerprint: Optional[str] = None
    customer_code: Optional[str] = None
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None
    alert_count: Optional[int] = None
    group_count: Optional[int] = None
    subjects: List[str] = []
    detections: List[str] = []
    tactics: List[str] = []
    score: Optional[int] = None
    band: Optional[str] = None
    copilot_alert_ids: List[int] = []
    followup_hits: Optional[int] = None


class CoverageOut(BaseModel):
    """Corpus-coverage summary over the correlation blocks (deployment-wide)."""

    model_config = ConfigDict(extra="ignore")

    total_rules: int
    with_related_rules: int
    with_enrichment_searches: int
    with_both: int
    with_neither: int
    total_related_rules: int
    total_enrichment_searches: int
    expensive_rules: int
    pivot_counts: Dict[str, int]
    window_counts: Dict[str, int]
