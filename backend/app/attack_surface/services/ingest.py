"""Storing the result of a finished job (#1468). See ``ingestion.py``."""

from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Dict

from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.services.ingest_discovery import Discovery
from app.attack_surface.services.ingest_probe import WebProbe
from app.attack_surface.services.ingest_scan import PortScan
from app.attack_surface.services.runner_client import RunnerResult

_KINDS = {"discover": Discovery, "scan": PortScan, "probe": WebProbe}


async def store_result(
    session: AsyncSession,
    job: AttackSurfaceScan,
    result: RunnerResult,
    alive: Callable[[], Awaitable[bool]],
) -> Dict[str, Any]:
    """Store a result, and answer the job's columns that come from it, with its ``error_code``."""
    return await _KINDS[job.kind](session, job, result.summary, alive).run(result.records())
