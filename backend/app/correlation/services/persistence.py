"""Persisting correlated incidents and their follow-up runs — schema-free, MinIO-backed.

Like File Analysis, the correlation engine keeps **no new database schema**: an incident and
the hunt around it are key lookups, so they are stored as JSON objects in MinIO (which CoPilot
already runs) under one bucket, tenant-isolated by key prefix. This is durable across restarts
and image pulls and adds no Alembic migration.

Layout (bucket ``correlation``):
    {cc}/runs/{run_id}/manifest.json                     -> CorrelationRun manifest (counts, alert id range)
    {cc}/runs/{run_id}/alerts.json                       -> CoPilot alert id -> incident id, for the alert page
    {cc}/runs/{run_id}/incidents/{incident_id}.json      -> full incident record (+ embedded follow-up)
    {cc}/runs/{run_id}/incidents/{incident_id}.sum.json  -> light summary row for listing

The manifest is written last: a run without one never finished, and no reader lists it.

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
from datetime import timedelta
from datetime import timezone
from typing import Any
from typing import Awaitable
from typing import Dict
from typing import Iterable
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


def _stored_time(value: Optional[datetime]) -> Optional[str]:
    """A naive-UTC time as the records store it (``YYYY-MM-DDTHH:MM:SS``), like ``serialize._iso``."""
    return value.replace(microsecond=0).isoformat() if value is not None else None


def parse_stored_time(value: Any) -> Optional[datetime]:
    """A stored ``YYYY-MM-DDTHH:MM:SS`` back to naive UTC; None for anything else."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo is not None else parsed


def followup_run_record(run: FollowupRun) -> Dict[str, Any]:
    """A follow-up hunt around an incident, flattened — the scope, the seeds, and each search.

    ``inputs`` (what the hunt searched), ``window_end`` and ``hunted_at`` are what a later run
    needs to reuse the hunt instead of searching again (``tick.hunt_is_final``).
    """
    results = [followup_result_record(r) for r in run.results]
    return {
        "incident_id": run.incident_id,
        "customer_code": run.customer_code,
        "scope": run.scope,
        "seeds": list(run.seeds),
        "inputs": run.inputs,
        "window_end": _stored_time(run.window_end),
        "hunted_at": _stored_time(run.hunted_at),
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

    async def list_dirs(self, prefix: str) -> List[str]:
        """The "directories" directly under ``prefix``, each as ``prefix + name + "/"``."""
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

    async def list_dirs(self, prefix: str) -> List[str]:
        found = set()
        for key in self._objects:
            rest = key[len(prefix) :] if key.startswith(prefix) else ""
            if "/" in rest:
                found.add(prefix + rest.split("/", 1)[0] + "/")
        return sorted(found)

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

    async def list_dirs(self, prefix: str) -> List[str]:
        """One level, not recursive: MinIO answers with the common prefixes, so a customer's runs
        are listed without listing every incident object in them."""
        await self._ensure_bucket()

        async def _op():
            client = await self._client()
            names: List[str] = []
            objects = client.list_objects(self.bucket, prefix=prefix, recursive=False)
            async for obj in objects:
                name = getattr(obj, "object_name", None) if obj is not None else None
                if name and name.endswith("/"):
                    names.append(name)
            return names

        try:
            return sorted(await self._retry(f"list_dirs {prefix}", _op))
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


RUN_ID_FORMAT = "%Y%m%dT%H%M%S%f"

#: How many objects the store reads at once: a run can hold hundreds of incidents, each its own object.
READ_CONCURRENCY = 16

#: A run without a manifest this old never finished (the process died mid-write): retention deletes it.
UNFINISHED_GRACE = timedelta(hours=6)


def new_run_id(now: Optional[datetime] = None) -> str:
    """A sortable run id: ``YYYYMMDDTHHMMSSssssss`` in UTC (lexicographic == chronological)."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime(RUN_ID_FORMAT)


def run_time(run_id: str) -> Optional[datetime]:
    """When a run started (naive UTC), from its id; None for an id ``new_run_id`` didn't make (a replay's own)."""
    try:
        return datetime.strptime(run_id, RUN_ID_FORMAT)
    except (TypeError, ValueError):
        return None


async def _gather_bounded(calls: Iterable[Awaitable[Any]], limit: int = READ_CONCURRENCY) -> List[Any]:
    """``asyncio.gather`` with at most ``limit`` awaited at once, results in order."""
    semaphore = asyncio.Semaphore(limit)

    async def one(call: Awaitable[Any]) -> Any:
        async with semaphore:
            return await call

    return list(await asyncio.gather(*(one(call) for call in calls)))


def _rebased_followup(record: Dict[str, Any], incident_id: int) -> Dict[str, Any]:
    """An earlier run's hunt, embedded in this run's incident (incidents are numbered per run)."""
    followup = dict(record)
    followup["incident_id"] = incident_id
    return followup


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
    def _runs_prefix(customer_code: str) -> str:
        return f"{customer_code}/runs/"

    @classmethod
    def _run_prefix(cls, customer_code: str, run_id: str) -> str:
        return f"{cls._runs_prefix(customer_code)}{run_id}/"

    @classmethod
    def _manifest_key(cls, customer_code: str, run_id: str) -> str:
        return f"{cls._run_prefix(customer_code, run_id)}manifest.json"

    @classmethod
    def _alerts_key(cls, customer_code: str, run_id: str) -> str:
        return f"{cls._run_prefix(customer_code, run_id)}alerts.json"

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
        reused: Optional[Dict[int, Dict[str, Any]]] = None,
        now: Optional[datetime] = None,
    ) -> str:
        """Persist every incident of one ``correlate(...)`` result, plus its alert index and manifest.

        ``followups`` maps incident id -> its follow-up run, embedded in that incident's record;
        ``reused`` maps incident id -> an earlier run's stored hunt record, embedded as it was.
        One correlation can span several customers; each incident is stored under its own
        customer's prefix. The manifest goes last, so a run is listed only once it is whole.
        Returns the ``run_id`` (generated when not given).
        """
        run_id = run_id or new_run_id(now)
        followups = followups or {}
        reused = reused or {}
        by_customer: Dict[str, List[int]] = {}
        alert_index: Dict[str, Dict[str, int]] = {}
        for incident in correlation.incidents:
            score = correlation.scores.get(incident.id)
            follow = followups.get(incident.id)
            if follow is not None:
                followup = followup_run_record(follow)
            elif incident.id in reused:
                followup = _rebased_followup(reused[incident.id], incident.id)
            else:
                followup = None
            record = incident_record(incident, score, run_id=run_id, followup=followup)
            await self.save_incident(incident.customer_code, run_id, record)
            by_customer.setdefault(incident.customer_code, []).append(incident.id)
            alerts = alert_index.setdefault(incident.customer_code, {})
            for alert_id in record.get("copilot_alert_ids") or []:
                alerts.setdefault(str(alert_id), incident.id)  # the lowest incident id, as a summary scan finds it

        created_at = (now or datetime.now(timezone.utc)).replace(microsecond=0).isoformat()
        for customer_code, ids in by_customer.items():
            alerts = alert_index.get(customer_code, {})
            alert_ids = [int(a) for a in alerts]
            await self.store.put_json(
                self._alerts_key(customer_code, run_id),
                {"schema_version": SCHEMA_VERSION, "run_id": run_id, "alerts": alerts},
            )
            manifest = {
                "schema_version": SCHEMA_VERSION,
                "run_id": run_id,
                "customer_code": customer_code,
                "created_at": created_at,
                "incident_count": len(ids),
                "incident_ids": sorted(ids),
                "alert_count": len(alert_ids),
                "alert_id_min": min(alert_ids) if alert_ids else None,
                "alert_id_max": max(alert_ids) if alert_ids else None,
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

        The summaries are fetched concurrently (``READ_CONCURRENCY`` at a time): a run can hold
        many incidents and each is its own object.
        """
        prefix = f"{self._run_prefix(customer_code, run_id)}incidents/"
        keys = [k for k in await self.store.list_prefix(prefix) if k.endswith(".sum.json")]
        rows = [row for row in await _gather_bounded(self.store.get_json(k) for k in keys) if row]
        rows.sort(key=lambda r: r.get("incident_id", 0))
        return rows

    async def _run_ids(self, customer_code: str) -> List[str]:
        """Every run id under a customer's prefix, finished or not, newest first."""
        prefix = self._runs_prefix(customer_code)
        names = await self.store.list_dirs(prefix)
        return sorted({name[len(prefix) :].rstrip("/") for name in names if name.startswith(prefix)} - {""}, reverse=True)

    async def list_runs(self, customer_code: str) -> List[Dict[str, Any]]:
        """Every finished run's manifest for a customer, newest first (run ids sort chronologically).

        The runs are listed one level deep (never every incident object in them), then their
        manifests are fetched concurrently; a run without one never finished and is left out.
        """
        run_ids = await self._run_ids(customer_code)
        manifests = await _gather_bounded(self.load_manifest(customer_code, run_id) for run_id in run_ids)
        found = [m for m in manifests if m]
        found.sort(key=lambda m: m.get("run_id", ""), reverse=True)
        return found

    async def find_incident_for_alert(self, customer_code: str, alert_id: int, max_runs: int = 50) -> Optional[Dict[str, Any]]:
        """The most recent incident that contains ``alert_id``, as the full record plus its ``run_id``
        — for surfacing correlation back on the alert it fused. Scans a customer's runs newest-first
        (a later run supersedes an earlier correlation of the same alert); ``None`` when none link it.

        A run whose alert id range leaves the alert out is skipped unread; otherwise its alert index
        (one object) answers. A run stored before the index existed is read summary by summary.
        """
        for manifest in (await self.list_runs(customer_code))[:max_runs]:
            run_id = manifest.get("run_id")
            if not run_id:
                continue
            low, high = manifest.get("alert_id_min"), manifest.get("alert_id_max")
            if isinstance(low, int) and isinstance(high, int) and not low <= alert_id <= high:
                continue
            index = await self.store.get_json(self._alerts_key(customer_code, run_id))
            if isinstance(index, dict) and isinstance(index.get("alerts"), dict):
                incident_id = index["alerts"].get(str(alert_id))
                if incident_id is None:
                    continue
                record = await self.load_incident(customer_code, run_id, incident_id)
                if record is not None:
                    return {"run_id": run_id, "incident": record}
                continue
            for summary in await self.list_incidents(customer_code, run_id):
                if alert_id in (summary.get("copilot_alert_ids") or []):
                    record = await self.load_incident(customer_code, run_id, summary.get("incident_id"))
                    if record is not None:
                        return {"run_id": run_id, "incident": record}
        return None

    async def latest_followups(self, customer_code: str) -> Dict[str, Dict[str, Any]]:
        """The hunts stored in a customer's newest finished run, by what they searched (``inputs``).

        What the next tick reuses (``tick.run_tick``'s ``previous``): the newest run carries every
        incident of its window with its hunt, fresh or itself reused, so one run is enough.
        """
        runs = await self.list_runs(customer_code)
        if not runs or not runs[0].get("run_id"):
            return {}
        run_id = runs[0]["run_id"]
        hunted = [s.get("incident_id") for s in await self.list_incidents(customer_code, run_id) if s.get("followup_hits") is not None]
        records = await _gather_bounded(self.load_incident(customer_code, run_id, incident_id) for incident_id in hunted)
        found: Dict[str, Dict[str, Any]] = {}
        for record in records:
            followup = (record or {}).get("followup")
            if isinstance(followup, dict) and followup.get("inputs"):
                found.setdefault(followup["inputs"], followup)
        return found

    # deletes ---------------------------------------------------------------
    async def delete_run(self, customer_code: str, run_id: str) -> int:
        """Remove a whole run (manifest + alert index + every incident + summary). Returns objects removed."""
        keys = await self.store.list_prefix(self._run_prefix(customer_code, run_id))
        for key in keys:
            await self.store.remove(key)
        return len(keys)

    async def prune_runs(self, customer_code: str, *, keep_recent: int, keep_days: int, now: Optional[datetime] = None) -> int:
        """Retention: the newest ``keep_recent`` finished runs, then the newest finished run of each
        UTC day of the last ``keep_days``; every other run of the engine's is deleted. Returns the
        runs deleted.

        Each run is a snapshot of its whole window, so one a day is enough to find an alert's
        incident after the alert leaves the window. A run that never finished is deleted once
        ``UNFINISHED_GRACE`` old. A run id ``new_run_id`` didn't make (a replay's own) is never touched.
        """
        moment = now or datetime.now(timezone.utc)
        clock = moment.astimezone(timezone.utc).replace(tzinfo=None) if moment.tzinfo is not None else moment
        oldest_day = (clock - timedelta(days=keep_days)).strftime("%Y%m%d")
        run_ids = await self._run_ids(customer_code)
        manifests = await _gather_bounded(self.load_manifest(customer_code, run_id) for run_id in run_ids)
        doomed: List[str] = []
        recent = 0
        kept_days = set()
        for run_id, manifest in zip(run_ids, manifests):
            started = run_time(run_id)
            if started is None:
                continue
            if manifest is None:
                if started < clock - UNFINISHED_GRACE:
                    doomed.append(run_id)
                continue
            day = run_id[:8]
            if recent < keep_recent:
                recent += 1
                kept_days.add(day)
            elif day < oldest_day or day in kept_days:
                doomed.append(run_id)
            else:
                kept_days.add(day)
        for run_id in doomed:
            await self.delete_run(customer_code, run_id)
        return len(doomed)
