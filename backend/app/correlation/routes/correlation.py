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
from app.correlation.domain.coverage import corpus_coverage
from app.correlation.domain.coverage import coverage_dict
from app.correlation.domain.followup import CorpusRule
from app.correlation.domain.triage import rank_summaries
from app.correlation.schema.correlation import CoverageOut
from app.correlation.schema.correlation import IncidentSummaryOut
from app.correlation.schema.correlation import RunManifestOut
from app.correlation.services.followup import build_corpus
from app.correlation.services.persistence import CorrelationStore
from app.correlation.services.persistence import MinioObjectStore
from app.middleware.customer_access import verify_customer_code_access
from loguru import logger

correlation_router = APIRouter()

#: Exposed at module level so tests can override it by identity (FastAPI keys overrides on the
#: dependency callable, and the scope check is created inline otherwise).
_scope_read = AuthHandler().require_any_scope("admin", "analyst")
_READ = [Security(_scope_read), Depends(verify_customer_code_access)]


def get_store() -> CorrelationStore:
    """The correlation store the routes read. Overridden in tests with an in-memory object store."""
    return CorrelationStore(MinioObjectStore())


async def get_corpus() -> Dict[str, CorpusRule]:
    """The CoPilot Searches corpus (with its correlation blocks), built from the shared rules
    cache via the auth-scope sidestep. Deployment-wide; degrades to an empty corpus if the cache
    is unavailable. Overridden in tests."""
    try:
        from app.integrations.copilot_searches.services.copilot_searches import rules_cache
        from app.integrations.copilot_searches.services.detection_catalog import _resolve_tactics_for_mitre_ids

        await rules_cache.ensure_fresh_nonblocking()
        return build_corpus(rules_cache.get_all_rules(), _resolve_tactics_for_mitre_ids)
    except Exception as exc:  # the catalog cache loads from GitHub; never fail the read over it
        logger.warning(f"correlation coverage: corpus unavailable ({type(exc).__name__}: {exc}); reporting empty")
        return {}


@correlation_router.get(
    "/coverage",
    response_model=CoverageOut,
    description="Deployment-wide coverage of the correlation: blocks across the CoPilot Searches corpus.",
    dependencies=[Security(_scope_read)],
)
async def coverage(corpus: Dict[str, CorpusRule] = Depends(get_corpus)) -> Dict[str, Any]:
    return coverage_dict(corpus_coverage(corpus))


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


@correlation_router.get(
    "/{customer_code}/alert/{alert_id}",
    description="The correlation incident this alert is part of (its fused siblings, links and score), or found=false. Surfaces correlation back on the alert it belongs to.",
    dependencies=_READ,
)
async def incident_for_alert(
    customer_code: str,
    alert_id: int,
    store: CorrelationStore = Depends(get_store),
) -> Dict[str, Any]:
    hit = await store.find_incident_for_alert(customer_code, alert_id)
    if hit is None:
        return {"found": False, "run_id": None, "incident": None}
    return {"found": True, "run_id": hit["run_id"], "incident": hit["incident"]}


#: Admin only: the simulate route writes (it runs the engine and persists a run). Everything else
#: here is read-only. The engine is still the only writer; this just seeds its input.
_scope_admin = AuthHandler().require_any_scope("admin")


@correlation_router.post(
    "/{customer_code}/simulate",
    description="DEMO (admin only): fabricate a realistic multi-alert incident, run the real engine over it (correlate + follow-up hunt), and persist a run so the UI has something to show.",
    dependencies=[Security(_scope_admin), Depends(verify_customer_code_access)],
)
async def simulate(
    customer_code: str,
    store: CorrelationStore = Depends(get_store),
    corpus: Dict[str, CorpusRule] = Depends(get_corpus),
) -> Dict[str, Any]:
    from app.correlation.services.demo import simulate_incident

    es = None
    try:
        from app.connectors.wazuh_indexer.utils.universal import create_wazuh_indexer_client_async

        es = await create_wazuh_indexer_client_async("Wazuh-Indexer")
    except Exception as exc:  # the hunt is best-effort; the incident still persists without it
        logger.warning(f"correlation simulate: indexer unavailable, hunt skipped ({type(exc).__name__}: {exc})")
    try:
        return await simulate_incident(customer_code, store, corpus, es=es)
    finally:
        if es is not None:
            try:
                await es.close()
            except Exception:
                pass
