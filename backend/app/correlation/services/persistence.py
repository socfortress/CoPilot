"""Persisting correlated incidents and their follow-up runs — schema-free, MinIO-backed.

Like File Analysis, the correlation engine keeps **no new database schema**: an incident and
the hunt around it are key lookups, so they are stored as JSON objects in MinIO (which CoPilot
already runs) under one bucket, tenant-isolated by key prefix. This is durable across restarts
and image pulls and adds no Alembic migration.

Layout (bucket ``correlation``):
    {cc}/runs/{run_id}/manifest.json                     -> CorrelationRun manifest (counts, span)
    {cc}/runs/{run_id}/incidents/{incident_id}.json      -> full incident record (+ embedded follow-up)
    {cc}/runs/{run_id}/incidents/{incident_id}.sum.json  -> light summary row for listing

The store takes an injectable ``ObjectStore`` so the engine's tests stay hermetic (no MinIO,
no network): ``InMemoryObjectStore`` in tests, ``MinioObjectStore`` in the app. The pure
record shapes live in ``domain.serialize``; this module adds the follow-up projection (whose
types live here in the services layer) and the run manifest, and composes them into the store.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
from dataclasses import dataclass
from datetime import datetime
from datetime import timezone
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Protocol

from loguru import logger

from app.correlation.domain.engine import Correlation
from app.correlation.domain.serialize import SCHEMA_VERSION
from app.correlation.domain.serialize import incident_record
from app.correlation.domain.serialize import incident_summary
from app.correlation.services.followup import FollowupRun


# --- follow-up projection (its types live in the services layer) -----------
def followup_result_record(result) -> Dict[str, Any]:
    candidate = result.candidate
    return {
        "rule_id": candidate.rule_id,
        "name": candidate.name,
        "source": candidate.source,
        "reason": candidate.reason,
        "priority": int(candidate.priority),
        "expensive": candidate.expensive,
        "pivot_on": list(candidate.pivot_on),
        "window": candidate.window,
        "query": result.query,
        "hits": result.hits,
        "error": result.error,
        "samples": list(result.samples),
    }


def followup_run_record(run: FollowupRun) -> Dict[str, Any]:
    """A follow-up hunt around an incident, flattened — the scope, the seeds, and each search."""
    results = [followup_result_record(r) for r in run.results]
    return {
        "incident_id": run.incident_id,
        "customer_code": run.customer_code,
        "scope": run.scope,
        "seeds": list(run.seeds),
        "result_count": len(results),
        "with_hits": sum(1 for r in results if r.get("hits")),
        "results": results,
    }


# --- object store abstraction ----------------------------------------------
class ObjectStore(Protocol):
    """The slice of object storage the correlation store needs. Async, JSON + listing."""

    async def put_json(self, key: str, obj: Dict[str, Any]) -> None:
        ...

    async def get_json(self, key: str) -> Optional[Dict[str, Any]]:
        ...

    async def list_prefix(self, prefix: str) -> List[str]:
        ...

    async def remove(self, key: str) -> None:
        ...


class InMemoryObjectStore:
    """A dict-backed ``ObjectStore`` for tests and for a store with no MinIO to reach."""

    def __init__(self) -> None:
        self._objects: Dict[str, bytes] = {}

    async def put_json(self, key: str, obj: Dict[str, Any]) -> None:
        self._objects[key] = json.dumps(obj, ensure_ascii=False).encode("utf-8")

    async def get_json(self, key: str) -> Optional[Dict[str, Any]]:
        blob = self._objects.get(key)
        return json.loads(blob.decode("utf-8")) if blob is not None else None

    async def list_prefix(self, prefix: str) -> List[str]:
        return sorted(k for k in self._objects if k.startswith(prefix))

    async def remove(self, key: str) -> None:
        self._objects.pop(key, None)


class MinioObjectStore:
    """A MinIO-backed ``ObjectStore`` reusing CoPilot's data-store session.

    Mirrors File Analysis's ``state_store``: a bucket created on first use, transient
    connection/timeout errors retried with backoff, logical misses returned as ``None``.
    """

    _TRANSIENT = None  # filled lazily to avoid importing aiohttp at module import

    def __init__(self, bucket: Optional[str] = None) -> None:
        self.bucket = bucket or os.getenv("CORRELATION_MINIO_BUCKET", "correlation")
        self._retries = int(os.getenv("CORRELATION_MINIO_RETRIES", "4"))
        self._backoff = float(os.getenv("CORRELATION_MINIO_BACKOFF", "0.5"))
        self._bucket_ready = False

    async def _client(self):
        from app.data_store.data_store_session import create_session

        return await create_session()

    def _transient(self):
        if MinioObjectStore._TRANSIENT is None:
            import aiohttp

            MinioObjectStore._TRANSIENT = (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError, OSError)
        return MinioObjectStore._TRANSIENT

    async def _retry(self, what: str, op):
        transient = self._transient()
        for attempt in range(self._retries):
            try:
                return await op()
            except transient as exc:  # type: ignore[misc]
                if attempt + 1 >= self._retries:
                    logger.error(f"MinIO {what} failed after {self._retries} attempts: {exc}")
                    raise
                delay = self._backoff * (2**attempt)
                logger.warning(f"MinIO {what} transient error {attempt + 1}/{self._retries}: {exc}; retry in {delay:.1f}s")
                await asyncio.sleep(delay)

    async def _ensure_bucket(self) -> None:
        if self._bucket_ready:
            return

        async def _op():
            client = await self._client()
            if not await client.bucket_exists(self.bucket):
                await client.make_bucket(self.bucket)
                logger.info(f"Created MinIO bucket {self.bucket}")

        await self._retry("ensure_bucket", _op)
        self._bucket_ready = True

    async def put_json(self, key: str, obj: Dict[str, Any]) -> None:
        await self._ensure_bucket()
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")

        async def _op():
            client = await self._client()
            await client.put_object(self.bucket, key, io.BytesIO(body), length=len(body), content_type="application/json")

        await self._retry(f"put_json {key}", _op)

    async def get_json(self, key: str) -> Optional[Dict[str, Any]]:
        await self._ensure_bucket()
        import aiohttp

        async def _op():
            client = await self._client()
            await client.stat_object(self.bucket, key)  # NoSuchKey (non-transient) -> re-raised -> None
            async with aiohttp.ClientSession() as session:
                response = await client.get_object(self.bucket, key, session)
                try:
                    return await response.read()
                finally:
                    response.close()

        try:
            data = await self._retry(f"get_json {key}", _op)
        except Exception:
            return None
        return json.loads(data.decode("utf-8"))

    async def list_prefix(self, prefix: str) -> List[str]:
        await self._ensure_bucket()

        async def _op():
            client = await self._client()
            names: List[str] = []
            objects = client.list_objects(self.bucket, prefix=prefix, recursive=True)
            async for obj in objects:
                name = getattr(obj, "object_name", None) if obj is not None else None
                if name:
                    names.append(name)
            return names

        try:
            return await self._retry(f"list_prefix {prefix}", _op)
        except Exception:
            return []

    async def remove(self, key: str) -> None:
        await self._ensure_bucket()

        async def _op():
            client = await self._client()
            try:
                await client.remove_object(self.bucket, key)
            except Exception:
                pass

        await self._retry(f"remove {key}", _op)


# --- the correlation store -------------------------------------------------
@dataclass(frozen=True)
class RunManifest:
    run_id: str
    customer_code: str
    created_at: str
    incident_count: int
    incident_ids: List[int]


def new_run_id(now: Optional[datetime] = None) -> str:
    """A sortable run id: ``YYYYMMDDTHHMMSSssssss`` in UTC (lexicographic == chronological)."""
    moment = now or datetime.now(timezone.utc)
    return moment.strftime("%Y%m%dT%H%M%S%f")


class CorrelationStore:
    """Save and read correlated incidents + their follow-up runs, one customer at a time.

    A *run* is one ``correlate(...)`` invocation (a replay or a scheduler tick). Incidents are
    numbered within a run, so the run id namespaces them. Follow-up runs are embedded in their
    incident's record (a hunt is per-incident), so one object carries both.
    """

    def __init__(self, store: ObjectStore) -> None:
        self.store = store

    # keys ------------------------------------------------------------------
    @staticmethod
    def _run_prefix(customer_code: str, run_id: str) -> str:
        return f"{customer_code}/runs/{run_id}/"

    @classmethod
    def _manifest_key(cls, customer_code: str, run_id: str) -> str:
        return f"{cls._run_prefix(customer_code, run_id)}manifest.json"

    @classmethod
    def _incident_key(cls, customer_code: str, run_id: str, incident_id: int) -> str:
        return f"{cls._run_prefix(customer_code, run_id)}incidents/{incident_id}.json"

    @classmethod
    def _summary_key(cls, customer_code: str, run_id: str, incident_id: int) -> str:
        return f"{cls._run_prefix(customer_code, run_id)}incidents/{incident_id}.sum.json"

    # writes ----------------------------------------------------------------
    async def save_incident(
        self,
        customer_code: str,
        run_id: str,
        record: Dict[str, Any],
    ) -> None:
        """Persist one incident record (full + light summary). ``record`` is JSON-safe."""
        incident_id = record["incident_id"]
        await self.store.put_json(self._incident_key(customer_code, run_id, incident_id), record)
        try:
            await self.store.put_json(self._summary_key(customer_code, run_id, incident_id), incident_summary(record))
        except Exception as exc:  # pragma: no cover - defensive; summary is an optimisation
            logger.warning(f"correlation summary write failed for {customer_code}/{run_id}/{incident_id}: {exc}")

    async def save_run(
        self,
        correlation: Correlation,
        *,
        run_id: Optional[str] = None,
        followups: Optional[Dict[int, FollowupRun]] = None,
        now: Optional[datetime] = None,
    ) -> str:
        """Persist every incident of one ``correlate(...)`` result, plus a run manifest.

        ``followups`` maps incident id -> its follow-up run, embedded in that incident's record.
        One correlation can span several customers; each incident is stored under its own
        customer's prefix. Returns the ``run_id`` (generated when not given).
        """
        run_id = run_id or new_run_id(now)
        followups = followups or {}
        by_customer: Dict[str, List[int]] = {}
        for incident in correlation.incidents:
            score = correlation.scores.get(incident.id)
            follow = followups.get(incident.id)
            record = incident_record(
                incident,
                score,
                run_id=run_id,
                followup=followup_run_record(follow) if follow is not None else None,
            )
            await self.save_incident(incident.customer_code, run_id, record)
            by_customer.setdefault(incident.customer_code, []).append(incident.id)

        created_at = (now or datetime.now(timezone.utc)).replace(microsecond=0).isoformat()
        for customer_code, ids in by_customer.items():
            manifest = {
                "schema_version": SCHEMA_VERSION,
                "run_id": run_id,
                "customer_code": customer_code,
                "created_at": created_at,
                "incident_count": len(ids),
                "incident_ids": sorted(ids),
            }
            await self.store.put_json(self._manifest_key(customer_code, run_id), manifest)
        return run_id

    # reads -----------------------------------------------------------------
    async def load_incident(self, customer_code: str, run_id: str, incident_id: int) -> Optional[Dict[str, Any]]:
        return await self.store.get_json(self._incident_key(customer_code, run_id, incident_id))

    async def load_manifest(self, customer_code: str, run_id: str) -> Optional[Dict[str, Any]]:
        return await self.store.get_json(self._manifest_key(customer_code, run_id))

    async def list_incidents(self, customer_code: str, run_id: str) -> List[Dict[str, Any]]:
        """The light summary rows for a run's incidents, by incident id.

        The summaries are fetched concurrently: a run can hold many incidents and each is its own
        object, so loading them one at a time made ``find_incident_for_alert`` (which scans run after
        run) crawl as runs accumulate.
        """
        prefix = f"{self._run_prefix(customer_code, run_id)}incidents/"
        keys = [k for k in await self.store.list_prefix(prefix) if k.endswith(".sum.json")]
        rows = [row for row in await asyncio.gather(*(self.store.get_json(k) for k in keys)) if row]
        rows.sort(key=lambda r: r.get("incident_id", 0))
        return rows

    async def list_runs(self, customer_code: str) -> List[Dict[str, Any]]:
        """Every run manifest for a customer, newest first (run ids sort chronologically). The
        manifests are fetched concurrently (one object each)."""
        prefix = f"{customer_code}/runs/"
        keys = [k for k in await self.store.list_prefix(prefix) if k.endswith("/manifest.json")]
        manifests = [m for m in await asyncio.gather(*(self.store.get_json(k) for k in keys)) if m]
        manifests.sort(key=lambda m: m.get("run_id", ""), reverse=True)
        return manifests

    async def find_incident_for_alert(self, customer_code: str, alert_id: int, max_runs: int = 25) -> Optional[Dict[str, Any]]:
        """The most recent incident that contains ``alert_id``, as the full record plus its ``run_id``
        — for surfacing correlation back on the alert it fused. Scans a customer's runs newest-first
        (a later run supersedes an earlier correlation of the same alert); ``None`` when none link it."""
        for manifest in (await self.list_runs(customer_code))[:max_runs]:
            run_id = manifest.get("run_id")
            if not run_id:
                continue
            for summary in await self.list_incidents(customer_code, run_id):
                if alert_id in (summary.get("copilot_alert_ids") or []):
                    record = await self.load_incident(customer_code, run_id, summary.get("incident_id"))
                    if record is not None:
                        return {"run_id": run_id, "incident": record}
        return None

    # deletes ---------------------------------------------------------------
    async def delete_run(self, customer_code: str, run_id: str) -> int:
        """Remove a whole run (manifest + every incident + summary). Returns objects removed."""
        keys = await self.store.list_prefix(self._run_prefix(customer_code, run_id))
        for key in keys:
            await self.store.remove(key)
        return len(keys)
