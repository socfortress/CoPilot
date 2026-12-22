"""Raw scan results in MinIO (#1468), bucket ``attack-surface``: what copilot-easm wrote, line for line, for
when someone has to check what a scan really said.

A result is copied as it arrives, never held whole in memory or on disk, once it has been stored in the
tables, and also when that failed. Losing one costs nothing else, so a failure is only logged. Keys are
``scans/<scan id>/result.ndjson``: nothing in them comes from a user or a scanned host.
"""

import hashlib
from contextlib import asynccontextmanager
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import Iterable
from typing import List
from typing import Tuple

from loguru import logger

from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.services.runner_client import RunnerClient

BUCKET = "attack-surface"
PART_SIZE = 16 << 20
MAX_BYTES = 1 << 30
CONTENT_TYPE = "application/x-ndjson"


async def new_client() -> Any:
    """A MinIO client. (The unit tests replace this.)"""
    from app.data_store.data_store_session import create_session

    return await create_session()


@asynccontextmanager
async def _minio() -> AsyncIterator[Any]:
    client = await new_client()
    try:
        yield client
    finally:
        await client.close_session()


class TooLarge(Exception):
    pass


class _Reader:
    """What ``put_object`` reads from, over a body that is still arriving. It counts and hashes on the way."""

    def __init__(self, chunks: AsyncIterator[bytes]) -> None:
        self._chunks = chunks
        self._waiting = bytearray()
        self._ended = False
        self._hash = hashlib.sha256()
        self.size = 0

    async def read(self, size: int) -> bytes:
        while not self._ended and len(self._waiting) < size:
            chunk = await anext(self._chunks, None)
            if chunk is None:
                self._ended = True
                break
            self.size += len(chunk)
            if self.size > MAX_BYTES:
                raise TooLarge
            self._hash.update(chunk)
            self._waiting.extend(chunk)
        part = bytes(self._waiting[:size])
        del self._waiting[:size]
        return part

    @property
    def sha256(self) -> str:
        return self._hash.hexdigest()


async def keep(runner: RunnerClient, job: AttackSurfaceScan) -> Dict[str, Any]:
    """Copy a job's result to MinIO, and answer the job's columns that say where it is. None of them when it
    couldn't be kept."""
    key = f"scans/{job.id}/result.ndjson"
    try:
        async with _minio() as client:
            if not await client.bucket_exists(BUCKET):
                await client.make_bucket(BUCKET)
            async with runner.raw_result(job.runner_job_id) as chunks:
                reader = _Reader(chunks)
                sent = {"length": -1, "part_size": PART_SIZE, "content_type": CONTENT_TYPE, "num_parallel_uploads": 1}
                await client.put_object(BUCKET, key, reader, **sent)
    except Exception as e:  # noqa: BLE001 - the scan is stored either way
        logger.warning(f"Attack surface: the raw result of job {job.id} wasn't kept ({type(e).__name__})")
        return {}
    return {"result_bucket": BUCKET, "result_object_key": key, "result_file_size": reader.size, "result_file_hash": reader.sha256}


async def delete(objects: Iterable[Tuple[str, str]]) -> List[str]:
    """Delete these ``(bucket, key)`` objects. The keys of those that are gone; one that isn't there is."""
    gone: List[str] = []
    async with _minio() as client:
        for bucket, key in objects:
            try:
                await client.remove_object(bucket, key)
                gone.append(key)
            except Exception as e:  # noqa: BLE001 - the next hour tries this one again
                logger.warning(f"Attack surface: raw result {key} couldn't be deleted ({type(e).__name__})")
    return gone
