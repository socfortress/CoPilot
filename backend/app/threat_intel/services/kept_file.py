"""A file that CoPilot keeps in MinIO and reads from memory: FIRST's EPSS scores (``epss_scores``) and CISA's list of known
exploited vulnerabilities (``kev_list``).

A job gets the file from whoever publishes it, so nobody waits for that. What is in it is only ever looked up by CVE, so
there is no table. Every process looks now and then for a newer file that another replica stored.
"""

import asyncio
import io
import time
from typing import Callable
from typing import Generic
from typing import Optional
from typing import Tuple
from typing import TypeVar

from loguru import logger
from miniopy_async.error import S3Error

from app.data_store.data_store_operations import create_bucket_if_not_exists
from app.data_store.data_store_session import create_session

#: How often a process looks for a newer file, and how soon again after MinIO didn't answer.
CHECK_SECONDS = 600
RETRY_SECONDS = 60
MINIO_TIMEOUT_SECONDS = 10
_NOT_STORED = frozenset({"NoSuchKey", "NoSuchBucket"})

Read = TypeVar("Read")


def _clock() -> float:
    return time.monotonic()


class KeptFile(Generic[Read]):
    """One such file. ``read`` makes of its content what is held in memory, and raises for one that isn't what it should be."""

    def __init__(self, label: str, bucket: str, name: str, content_type: str, read: Callable[[bytes], Read]):
        self.label, self.bucket, self.name, self.content_type = label, bucket, name, content_type
        self._read = read
        self.forget()

    def forget(self) -> None:
        """Drops what this process holds (tests)."""
        self._held: Optional[Read] = None
        #: MinIO's etag of the file that ``_held`` came from.
        self._etag: Optional[str] = None
        self._next_check = 0.0
        self._lock = asyncio.Lock()

    async def current(self) -> Optional[Read]:
        """What is in the file; None while CoPilot has none. Never raises."""
        if _clock() >= self._next_check:
            async with self._lock:
                if _clock() >= self._next_check:
                    await self._load()
        return self._held

    async def keep(self, value: Read, content: bytes) -> None:
        """Stores a new file and uses it. If MinIO refuses it, the older one there can come back into use, until the next refresh."""
        try:
            self._etag = await self._write(content)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{self.label}: the new file could not be stored: {type(e).__name__}")
        self._held = value

    async def _load(self) -> None:
        """Takes MinIO's file when it isn't the one in memory, which stays when MinIO can't be read."""
        again_in = CHECK_SECONDS
        try:
            stored = await asyncio.wait_for(self._read_if_changed(), MINIO_TIMEOUT_SECONDS)
            if stored is not None:
                content, etag = stored
                self._held = await asyncio.to_thread(self._read, content)
                self._etag = etag
        except Exception as e:  # noqa: BLE001 - a page without it beats no page
            logger.warning(f"{self.label}: the stored file could not be read: {type(e).__name__}")
            again_in = RETRY_SECONDS
        self._next_check = _clock() + again_in

    async def _read_if_changed(self) -> Optional[Tuple[bytes, Optional[str]]]:
        """MinIO's file and its etag; None when there is none or it is the one in memory."""
        async with await create_session() as client:
            try:
                stored = await client.stat_object(self.bucket, self.name)
                if stored.etag == self._etag:
                    return None
                response = await client.get_object(self.bucket, self.name)
            except S3Error as e:
                if e.code in _NOT_STORED:
                    return None
                raise
            try:
                return await response.read(), stored.etag
            finally:
                response.close()

    async def _write(self, content: bytes) -> Optional[str]:
        """Replaces MinIO's file; its new etag."""
        await create_bucket_if_not_exists(self.bucket)
        async with await create_session() as client:
            stored = io.BytesIO(content)
            written = await client.put_object(self.bucket, self.name, stored, length=len(content), content_type=self.content_type)
            return written.etag
