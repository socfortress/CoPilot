"""Correlation engine read API: ``/api/correlation``.

Read-only. The engine writes incidents to the store (``services.persistence``); this surface
reads them back for the UI and for anyone inspecting a run. Every route names its tenant in the
path and carries both guards — ``require_any_scope("admin","analyst")`` ("may this role reach
the route") and ``verify_customer_code_access`` ("is this caller entitled to *this* tenant"),
the pattern #1050 established for every ``{customer_code}`` route. There is no write route: the
engine is the only writer.

The store is a dependency (``get_store``) so it can be overridden in tests with an in-memory
object store — no MinIO, no network. The scope dependency is a module-level callable
(``_scope_read``) for the same reason: a test overrides it by identity.
"""

from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Security

from app.auth.utils import AuthHandler
from app.correlation.domain.triage import rank_summaries
from app.correlation.schema.correlation import IncidentSummaryOut
from app.correlation.schema.correlation import RunManifestOut
from app.correlation.services.persistence import CorrelationStore
from app.correlation.services.persistence import MinioObjectStore
from app.middleware.customer_access import verify_customer_code_access

correlation_router = APIRouter()

#: Exposed at module level so tests can override it by identity (FastAPI keys overrides on the
#: dependency callable, and the scope check is created inline otherwise).
_scope_read = AuthHandler().require_any_scope("admin", "analyst")
_READ = [Security(_scope_read), Depends(verify_customer_code_access)]


def get_store() -> CorrelationStore:
    """The correlation store the routes read. Overridden in tests with an in-memory object store."""
    return CorrelationStore(MinioObjectStore())


@correlation_router.get(
    "/{customer_code}/runs",
    response_model=List[RunManifestOut],
    description="Correlation runs for this customer, newest first (a run = one correlate() pass).",
    dependencies=_READ,
)
async def list_runs(customer_code: str, store: CorrelationStore = Depends(get_store)) -> List[Dict[str, Any]]:
    return await store.list_runs(customer_code)


@correlation_router.get(
    "/{customer_code}/runs/{run_id}",
    response_model=RunManifestOut,
    description="One correlation run's manifest (counts, span, incident ids).",
    dependencies=_READ,
)
async def get_run(customer_code: str, run_id: str, store: CorrelationStore = Depends(get_store)) -> Dict[str, Any]:
    manifest = await store.load_manifest(customer_code, run_id)
    if manifest is None:
        raise HTTPException(status_code=404, detail="correlation run not found")
    return manifest


@correlation_router.get(
    "/{customer_code}/runs/{run_id}/incidents",
    response_model=List[IncidentSummaryOut],
    description="The incidents of a run, as light summary rows (no groups/links/follow-up hits).",
    dependencies=_READ,
)
async def list_incidents(customer_code: str, run_id: str, store: CorrelationStore = Depends(get_store)) -> List[Dict[str, Any]]:
    return await store.list_incidents(customer_code, run_id)


@correlation_router.get(
    "/{customer_code}/runs/{run_id}/triage",
    response_model=List[IncidentSummaryOut],
    description="A run's incidents as the analyst worklist: most urgent first (band, score, oldest).",
    dependencies=_READ,
)
async def triage(customer_code: str, run_id: str, store: CorrelationStore = Depends(get_store)) -> List[Dict[str, Any]]:
    return rank_summaries(await store.list_incidents(customer_code, run_id))


@correlation_router.get(
    "/{customer_code}/runs/{run_id}/incidents/{incident_id}",
    description="One incident in full: groups, links, score with factors, and the embedded follow-up hunt.",
    dependencies=_READ,
)
async def get_incident(
    customer_code: str,
    run_id: str,
    incident_id: int,
    store: CorrelationStore = Depends(get_store),
) -> Dict[str, Any]:
    record = await store.load_incident(customer_code, run_id, incident_id)
    if record is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return record
